"""Teaching translations retain source limits and causal negative branches."""

import copy
import hashlib
from pathlib import Path

import pytest

from ict_bot.tools.af10_playbook_examples import SOURCES, example, execute
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.runner import brief, episode_identity, run_episode
from pa_agent.ict_bot.playbook.scenario_engine import Session

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research/case_candidates"
)


@pytest.mark.parametrize("case_id", SOURCES)
def test_source_bound_teaching_translations_trigger_only_after_declared_confirmation(case_id):
    value = example(case_id, SOURCE)
    source = SOURCE / SOURCES[case_id]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == value["source_sha256"]
    assert value["source_record"]["empirical_trade_evidence"] is False
    early = copy.deepcopy(value)
    early["positive"]["manifest"]["until"] = value["expectation"]["early_until"]
    assert not execute(early, "positive")["activations"]
    positive, negative = execute(value, "positive"), execute(value, "negative")
    assert len(positive["activations"]) == 1
    assert positive["activations"][0]["at"] == value["expectation"]["trigger_at"]
    assert not negative["activations"] and not negative["paper"]
    if case_id == "AF10-C02":
        activation = positive["activations"][0]
        begin, _end = value["expectation"]["later_expansion_window"]
        assert value["expectation"]["news_at"] < activation["bindings"]["sweep"]["start"]
        assert activation["at"] < begin
        assert positive["paper"][0]["closed_at"] >= begin
    if case_id == "AF10-C04":
        assert positive["activations"][0]["script"]["direction"] == "short"
        assert any(row["event"] == "scenario_invalidated" for row in negative["events"])
    assert hashlib.sha256(source.read_bytes()).hexdigest() == value["source_sha256"]


def test_flow_reset_does_not_remove_an_existing_position_protection():
    value = example("AF10-C01", SOURCE)
    packet = copy.deepcopy(value["positive"])
    origin = packet["decisions"][0]["asof"] - 45 * MINUTE
    at = origin + 72 * MINUTE
    bars = [Bar(**row) for row in packet["bars"]]
    frozen = brief(
        bars, XYZ, at, packet["manifest"]["sessions"], episode_identity(packet["manifest"])
    )
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    packet["decisions"].append(
        {
            "asof": at,
            "delivered": at + 1,
            "script": {
                "snapshot": frozen["snapshot"],
                "mode": "no_trade",
                "thesis": "engineering flow reset",
                "refs": [anchor],
                "expires": at + 5 * MINUTE,
            },
        }
    )
    packet["manifest"]["until"] = at + 1
    session = Session(bars, packet["manifest"])
    session.receive(packet["decisions"][0])
    session.advance(at)
    assert session.trade is not None and session.trade.status == "open"
    protection = session.trade.stop, session.trade.remaining
    session.receive(packet["decisions"][1])
    assert session.trade.status == "open"
    assert (session.trade.stop, session.trade.remaining) == protection
    result = run_episode(bars, packet["manifest"], packet["decisions"])
    assert len(result["activations"]) == 1
    assert len(result["paper"]) == 1 and result["paper"][0]["status"] == "open"
    assert any(row["event"] == "no_trade" for row in result["events"])


@pytest.mark.parametrize("case_id", ["AF10-C02", "AF10-C04"])
def test_es_sweeps_while_nq_holds_its_own_prior_structure_as_in_source(case_id):
    value = example(case_id, SOURCE)
    packet = value["positive"]
    activation = execute(value, "positive")["activations"][0]
    event = activation["bindings"]["sweep"]
    bearish = case_id == "AF10-C04"
    extrema = []
    for market in XYZ:
        rows = [Bar(**row) for row in packet["bars"] if row["market"] == market]
        prior = [row for row in rows if row.end <= packet["decisions"][0]["asof"]]
        current = [row for row in rows if event["start"] <= row.start and row.end <= event["end"]]
        extrema.append(
            (max(row.h for row in prior), max(row.h for row in current))
            if bearish
            else (min(row.l for row in prior), min(row.l for row in current))
        )
    (old_nq, now_nq), (old_es, now_es) = extrema
    assert now_nq < old_nq if bearish else now_nq > old_nq
    assert now_es > old_es if bearish else now_es < old_es
    predicates = packet["decisions"][0]["script"]["scenarios"][0]["trigger"]["children"]
    assert any(row["pred"] == "pair_beyond" and row["market"] == XYZ[1] for row in predicates)
    assert any(row["pred"] == "pair_not_beyond" and row["market"] == XYZ[0] for row in predicates)
