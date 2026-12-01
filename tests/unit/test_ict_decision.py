import copy
from decimal import Decimal as D

import pytest

from pa_agent.ict_bot import decision
from pa_agent.ict_bot.simulation import Plan, Simulation
from pa_agent.ict_bot.snapshot import Candle, build_packet

BASE = 1_793_194_500_000
MANIFEST = "a" * 64
CATALOG = "b" * 64


def inputs():
    packet = build_packet(
        cutoff_ms=BASE,
        frozen_at_ms=BASE + 1000,
        bars=[
            Candle(
                "US100-USDT-SWAP",
                "5m",
                BASE - 300_000,
                BASE,
                BASE + 500,
                D(100),
                D(105),
                D(95),
                D(102),
                True,
            )
        ],
        required_windows={"US100-USDT-SWAP": {"5m": 1}},
        knowledge_digest=MANIFEST,
        profile_digest="c" * 64,
        entry_hard_expiry_ms=BASE + 1_800_000,
    )
    knowledge = {
        "catalog_sha256": CATALOG,
        "catalog": {
            "models": [{"id": "model-a"}],
            "scenarios": [{"id": "wait-a"}],
            "management_actions": [{"id": "hold-a"}],
        },
        "knowledge": {
            "manifest_sha256": MANIFEST,
            "effective_units": [{"id": "unit-a"}],
            "full_concepts": [{"id": "concept-a"}],
            "full_experiences": [{"id": "exp-a"}],
            "claim_boundaries": [{"id": "claim-a"}],
        },
    }
    draft = {
        "schema_version": "ict_decision_draft_v1",
        "job_id": "job-a",
        "packet_digest": packet.digest,
        "knowledge_manifest_sha256": MANIFEST,
        "catalog_sha256": CATALOG,
        "action": "wait",
        "analysis": {
            "background": "Current evidence allows competing paths.",
            "primary_path": "Study a reversal if subsequent evidence supports it.",
            "alternative_path": "The prior direction may continue.",
            "wait_for": "Reassess after the selected numerical observation.",
            "invalidation": "Reconsider the thesis if its structural premise fails.",
            "context_memo": "A historical opinion, not a new price fact.",
        },
        "references": {
            "fact_ids": [packet.to_dict()["facts"][0]["fact_id"]],
            "knowledge_ids": ["unit-a", "concept-a"],
            "experience_ids": [],
            "claim_ids": ["claim-a"],
            "catalog_ids": ["wait-a"],
        },
        "entry_plan": None,
        "management": None,
        "watch_plan": [
            {
                "id": "observe-a",
                "kind": "zone_touch",
                "symbol": "US100-USDT-SWAP",
                "expires_ms": BASE + 1_800_000,
                "lower": "106",
                "upper": "108",
                "level": None,
                "due_ms": None,
                "reason": "Reassess the selected area.",
            }
        ],
    }
    return packet, knowledge, draft


def validate(draft=None, *, delivered=BASE + 2000, simulation=None):
    packet, knowledge, original = inputs()
    return decision.validate_decision(
        original if draft is None else draft,
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        delivered_at_ms=delivered,
        simulation=simulation,
    )


def entry_draft():
    draft = inputs()[2]
    draft["action"] = "propose_entry"
    draft["entry_plan"] = {
        "side": "buy",
        "order_type": "limit",
        "entry": "100",
        "stop": "95",
        "target": "110",
        "expires_ms": BASE + 1_200_000,
        "reason": "The model owns the structural invalidation and target selection.",
    }
    return draft


def test_wait_only_installs_factual_watches_bound_to_host_delivery():
    result = validate()
    assert result.plan is None and result.command is None
    assert result.watches[0].available_ms == BASE + 2000
    assert result.watches[0].id == "job-a:observe-a"
    value = result.to_dict()
    assert value["draft"] == inputs()[2]
    assert value["exchange_execution_enabled"] is False
    assert value["professional_judgment_verified"] is False
    assert value["order_math"] is None
    value["draft"]["analysis"]["background"] = "mutated"
    assert result.to_dict()["draft"]["analysis"]["background"] != "mutated"


def test_entry_preserves_model_prices_and_only_computes_gross_math():
    result = validate(entry_draft())
    assert result.plan.entry == D(100) and result.plan.stop == D(95)
    assert result.plan.available_ms == BASE + 2000
    assert result.to_dict()["order_math"] == {
        "risk_price": "5",
        "reward_price": "10",
        "gross_reward_risk": "2",
        "net_reward_risk": None,
        "cost_coverage": "unknown",
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("job_id", "other-job"),
        ("packet_digest", "d" * 64),
        ("catalog_sha256", "e" * 64),
        ("knowledge_manifest_sha256", "f" * 64),
    ],
)
def test_identity_mismatch_is_not_relabelled_or_repaired(field, value):
    draft = inputs()[2]
    draft[field] = value
    with pytest.raises(ValueError, match="identity"):
        validate(draft)


@pytest.mark.parametrize(
    "group",
    [
        "fact_ids",
        "knowledge_ids",
        "experience_ids",
        "claim_ids",
        "catalog_ids",
    ],
)
def test_references_must_exist_in_the_actually_delivered_resources(group):
    draft = inputs()[2]
    draft["references"][group] = ["not-delivered"]
    with pytest.raises(ValueError, match="reference"):
        validate(draft)


def test_uncertainty_is_not_an_automatic_veto_of_a_supported_model_opinion():
    # Existing unresolved boundaries may be acknowledged; professional use is separately reviewed.
    assert validate(entry_draft()).plan is not None


@pytest.mark.parametrize("extra", ["estimated_win_rate", "pa_trace", "runtime_ready", "execute"])
def test_pa_or_host_authority_fields_are_not_part_of_the_ict_draft(extra):
    draft = inputs()[2] | {extra: True}
    with pytest.raises(ValueError):
        validate(draft)


def test_late_response_and_expired_watch_cannot_be_rebased_from_delivery():
    with pytest.raises(ValueError, match="expired"):
        validate(delivered=BASE + 300_000)
    draft = inputs()[2]
    draft["watch_plan"][0]["expires_ms"] = BASE + 1500
    with pytest.raises(ValueError):
        validate(draft)


def test_future_confirmation_remains_wait_and_cannot_hide_a_plan():
    draft = entry_draft()
    draft["action"] = "wait"
    with pytest.raises(ValueError, match="action"):
        validate(draft)
    draft = entry_draft()
    draft["entry_plan"]["stop"] = "101"
    with pytest.raises(ValueError, match="geometry"):
        validate(draft)


def test_partial_bar_watch_does_not_become_a_backdated_whole_bar_watch():
    draft = inputs()[2]
    draft["watch_plan"][0] = {
        "id": "time",
        "kind": "time_due",
        "symbol": "US100-USDT-SWAP",
        "expires_ms": BASE + 900_000,
        "lower": None,
        "upper": None,
        "level": None,
        "due_ms": BASE + 1000,
        "reason": "Old due time cannot be shifted forward.",
    }
    with pytest.raises(ValueError):
        validate(draft)


def test_abstention_is_explicit_and_not_an_invented_trade_or_wait():
    draft = inputs()[2]
    draft["action"] = "abstain"
    draft["references"] = {k: [] for k in draft["references"]}
    draft["watch_plan"] = []
    assert validate(draft).to_dict()["draft"]["action"] == "abstain"


def test_simulation_management_binds_exact_plan_revision_and_state():
    state = Simulation(
        Plan(
            "old-plan",
            "US100-USDT-SWAP",
            "buy",
            D(100),
            D(95),
            D(110),
            BASE - 120_000,
            BASE + 900_000,
        )
    ).to_dict()
    draft = inputs()[2]
    draft["action"] = "manage"
    draft["management"] = {
        "plan_id": "old-plan",
        "expected_revision": 0,
        "action": "cancel",
        "fraction": None,
        "new_stop": None,
        "reason": "The model invalidated the pending plan.",
    }
    result = validate(draft, simulation=state)
    assert result.command.plan_id == "old-plan"
    assert result.command.available_ms == BASE + 2000
    wrong = copy.deepcopy(state)
    wrong["revision"] = 1
    with pytest.raises(ValueError, match="revision"):
        validate(draft, simulation=wrong)
    draft["management"]["action"] = "exit"
    with pytest.raises(ValueError, match="state"):
        validate(draft, simulation=state)
    with pytest.raises(ValueError, match="active"):
        validate(entry_draft(), simulation=state)


def test_pairing_watch_is_not_silently_installed_on_primary_only_observer():
    draft = inputs()[2]
    draft["watch_plan"][0]["symbol"] = "US500-USDT-SWAP"
    with pytest.raises(ValueError):
        validate(draft)


def test_schema_has_ict_fields_without_pa_setup_trace_or_probability():
    schema = decision.DecisionDraft.model_json_schema()
    assert schema["additionalProperties"] is False
    assert "watch_plan" in schema["properties"]
    assert not {"estimated_win_rate", "trace", "setup_type"} & set(schema["properties"])


@pytest.mark.parametrize("watch_value", [None, "not-a-list", [None], [17]])
def test_malformed_watches_have_a_validation_failure(watch_value):
    draft = inputs()[2]
    draft["watch_plan"] = watch_value
    with pytest.raises(ValueError):
        validate(draft)


def test_model_cannot_extend_frozen_host_entry_lifetime():
    draft = entry_draft()
    draft["entry_plan"]["expires_ms"] = BASE + 10 * 365 * 86_400_000
    with pytest.raises(ValueError, match="expiry"):
        validate(draft)


def test_extended_source_references_require_actual_host_read_receipts():
    packet, knowledge, draft = inputs()
    knowledge["reference_knowledge"] = {
        "effective_units": [{"id": "extended-unit"}],
        "claim_boundaries": [{"id": "extended-claim"}],
        "full_cases": [{"id": "source-case"}],
    }
    draft["references"]["knowledge_ids"] = ["extended-unit"]
    draft["references"]["claim_ids"] = ["extended-claim"]
    draft["references"]["source_case_ids"] = ["source-case"]
    with pytest.raises(ValueError, match="reference"):
        decision.validate_decision(
            draft, job_id="job-a", packet=packet, knowledge=knowledge, delivered_at_ms=BASE + 2000
        )
    result = decision.validate_decision(
        draft,
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        delivered_at_ms=BASE + 2000,
        read_unit_ids=["extended-unit"],
        read_claim_ids=["extended-claim"],
        read_case_ids=["source-case"],
    )
    assert result.to_dict()["draft"]["references"]["source_case_ids"] == ["source-case"]
