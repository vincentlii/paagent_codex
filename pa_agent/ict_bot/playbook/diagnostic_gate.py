"""Read-only diagnostic finalization shared by replay and release evidence."""

import json

from .runner import digest


def diagnostic_status(db, cohort):
    result = {
        "state": "not_registered",
        "registered": False,
        "finalized": False,
        "qualified": False,
        "blinding_rejected": False,
    }
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if "diagnostic_plan" not in tables:
        return result
    plan_row = db.execute("SELECT sha,body FROM diagnostic_plan WHERE id=1").fetchone()
    if plan_row is None:
        return result
    result["registered"] = True
    result["state"] = "identity_invalid"
    plan_sha, encoded = plan_row
    plan = json.loads(encoded)
    if digest(plan) != plan_sha or plan.get("cohort") != cohort:
        return result
    case_ids = plan.get("case_ids", [])
    present = {row[0] for row in db.execute("SELECT id FROM cases")}
    if not case_ids or not set(case_ids) <= present:
        return result | {"state": "case_scope_invalid"}
    if not {"diagnostic_calls", "diagnostic_findings"} <= tables:
        return result | {"state": "final_report_required"}
    calls = db.execute("SELECT case_id,role,receipt FROM diagnostic_calls").fetchall()
    if not calls or any(row[2] is None for row in calls):
        return result | {"state": "calls_unresolved"}
    row = db.execute("SELECT body FROM diagnostic_findings WHERE id=?", (plan_sha,)).fetchone()
    if row is None:
        return result | {"state": "final_report_required"}
    finding = json.loads(row[0])
    if (
        finding.get("cohort") != cohort
        or finding.get("diagnostic_sha256") != plan_sha
        or finding.get("finalized") is not True
        or type(finding.get("complete")) is not bool
        or type(finding.get("blinding_rejected")) is not bool
    ):
        return result
    result["finalized"] = True
    result["blinding_rejected"] = finding["blinding_rejected"]
    roles = set(plan.get("roles", []))
    actual = {(case_id, role) for case_id, role, _ in calls}
    if any(case_id not in case_ids or role not in roles for case_id, role in actual) or any(
        (case_id, role) not in actual for case_id in case_ids for role in roles - {"recall"}
    ):
        return result | {"state": "call_scope_invalid", "finalized": False}
    if not {"consistency_2", "consistency_3", "recall"} <= roles:
        return result | {"state": "limited_panel"}
    if not any(role == "recall" for _, role in actual):
        return result | {"state": "limited_panel"}
    if not finding["complete"] or any(json.loads(row[2]).get("status") != "valid" for row in calls):
        return result | {"state": "incomplete"}
    if result["blinding_rejected"]:
        return result | {"state": "blinding_rejected"}
    return result | {"state": "qualified", "qualified": True}
