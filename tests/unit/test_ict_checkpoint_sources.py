"""A resumed engine must bind source values and paired evidence, not only IDs."""

import json
from dataclasses import replace

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.runner import canonical, episode_brief
from pa_agent.ict_bot.playbook.scenario_engine import Session
from tests.unit.test_ict_scenarios import scenario_inputs


def saved():
    rows, manifest, _, envelope = scenario_inputs()
    session = Session(rows, manifest)
    session.receive(envelope)
    session.advance(70 * MINUTE)
    checkpoint = json.loads(canonical(session.checkpoint([envelope])))
    return rows, manifest, envelope, checkpoint, session


@pytest.mark.parametrize("mutation", ["primary_price", "paired_price", "known", "volume"])
def test_same_ids_cannot_hide_changed_source_payload_on_restore(mutation):
    rows, manifest, envelope, checkpoint, _ = saved()
    market = XYZ[1] if mutation == "paired_price" else XYZ[0]
    changed = []
    for row in rows:
        if row.market == market and row.start == 0:
            update = (
                {"h": "105"}
                if mutation == "primary_price"
                else {"l": "90"}
                if mutation == "paired_price"
                else {"known": row.known + 1}
                if mutation == "known"
                else {"volume": "1"}
            )
            row = replace(row, **update)
        changed.append(row)
    with pytest.raises(ValueError, match="source payload"):
        Session.restore(changed, manifest, checkpoint, [envelope])


def test_source_append_and_order_change_preserve_original_checkpoint():
    rows, manifest, envelope, checkpoint, original = saved()
    extended = list(reversed(rows)) + [
        Bar(market, 85 * MINUTE, 86 * MINUTE, 86 * MINUTE, "122", "125", "120", "123", market)
        for market in XYZ
    ]
    restored, count = Session.restore(extended, manifest, checkpoint, [envelope])
    assert count == 1
    assert canonical(restored.report(80 * MINUTE)) == canonical(original.report(80 * MINUTE))


def test_legacy_unbound_checkpoint_is_not_silently_certified():
    rows, manifest, envelope, checkpoint, _ = saved()
    for key in ("source_count", "source_payload_prefix", "checkpoint_protocol"):
        checkpoint.pop(key, None)
    with pytest.raises(ValueError, match="source payload"):
        Session.restore(rows, manifest, checkpoint, [envelope])


def test_host_accepts_late_minute_without_changing_the_earlier_snapshot(tmp_path):
    from pa_agent.ict_bot.playbook.host import Host

    rows, config, _, _ = scenario_inputs()
    earlier = 64 * MINUTE
    received = 65 * MINUTE + 3
    missing = next(row for row in rows if row.market == XYZ[0] and row.start == 44 * MINUTE)
    initial = [row for row in rows if row.known <= earlier and row != missing]
    manifest = {key: value for key, value in config.items() if key not in ("until", "quotes")}
    path = tmp_path / "paper.sqlite"
    host = Host(path, manifest, opening=90 * MINUTE, teaching="engineering fixture")
    host.ingest(initial, None, now=earlier)
    host.step(earlier)
    before = episode_brief(initial, manifest, earlier)
    late = replace(missing, known=received)
    host.ingest([late], None, now=received)
    result = host.step(received)
    assert not result.get("recovery_required")
    restored = Host(path, manifest, opening=90 * MINUTE, teaching="engineering fixture")
    assert canonical(restored.step(received)) == canonical(result)
    assert restored._session.frozen(earlier) == before
    facts = restored._session.frozen(received)["markets"][XYZ[0]]["frames"]["15"]
    assert next(row for row in facts if row["end"] == 45 * MINUTE)["known"] == received


def test_late_gap_does_not_replace_original_active_paper_resolution():
    rows, manifest, _, envelope = scenario_inputs()
    missing = next(row for row in rows if row.market == XYZ[0] and row.start == 71 * MINUTE)
    initial = [row for row in rows if row.known <= 73 * MINUTE and row != missing]
    session = Session(initial, manifest)
    session.receive(envelope)
    original = session.report(73 * MINUTE)
    assert original["paper"][0]["status"] == "closed"
    assert original["paper"][0]["resolutions"][-1]["reason"] == "missing_or_changed_contract_path"
    original_bytes = canonical(original)
    checkpoint = json.loads(canonical(session.checkpoint([envelope])))

    extended = [*initial, replace(missing, known=74 * MINUTE + 1)]
    session.update(extended, manifest["quotes"])
    restored, count = Session.restore(extended, manifest, checkpoint, [envelope])
    assert count == 1
    assert canonical(session.report(74 * MINUTE + 1)) == original_bytes
    assert canonical(restored.report(74 * MINUTE + 1)) == original_bytes
