"""An older candidate is frozen, discoverable, and usable after delivery."""

import json
from datetime import date

import pytest

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import Script
from pa_agent.ict_bot.playbook.runner import (
    blind_brief,
    brief,
    canonical,
    transport_json,
    validate_frozen_script,
)
from tests.unit.test_ict_time_map import bar


def test_archive_queries_by_formation_and_delivers_provenance_under_shared_receipt_clock():
    day = date(2026, 11, 6)
    start, asof = ny_at(day, 2, 30), ny_at(day, 12)
    origin = start + 5 * MINUTE
    rows = [
        bar(t, opening="110", high="112", low="109", close="110", known=asof)
        if origin <= t < origin + 15 * MINUTE
        else bar(t, known=asof)
        for t in range(start, asof, MINUTE)
    ]
    native = Bar(XYZ[0], ny_at(day, 6), ny_at(day, 10), asof, 120, 121, 119, 120, XYZ[0])
    rows.append(native)
    frozen = brief(
        rows, XYZ, asof, [[start, asof]], "fixture", brief_profile="candidate_catalog_v1"
    )
    data = frozen["markets"][XYZ[0]]
    archived = next(
        row
        for row in data["archived_candidates"]
        if row["frame"] == "5" and row["kind"] == "gap_up"
    )
    assert archived["known"] == asof and archived not in data["candidates"]
    catalogue = FrozenCatalogue(frozen)
    assert catalogue.facts[native.id]["o"] == 100
    assert catalogue.facts[f"venue_native_4h:{native.id}"]["o"] == 120
    catalogue.brief()
    alias = catalogue.aliases[archived["id"]]
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "no_trade",
        "thesis": "Earlier gap is available as background.",
        "refs": [alias],
        "expires": asof + MINUTE,
    }
    with pytest.raises(ValueError, match="unread fact"):
        catalogue.resolve(raw)
    query = {
        "snapshot": frozen["snapshot"],
        "market": XYZ[0],
        "kind": "gap_up",
        "frame": "archive_5m",
        "start": start,
        "end": start + 30 * MINUTE,
    }
    listed = json.loads(catalogue.call("list_facts", canonical(query)))
    assert any(row.startswith(alias + "\t") for row in listed["rows"])
    assert catalogue.brief()["markets"][XYZ[0]]["candidate_archive"]
    found = json.loads(
        catalogue.call(
            "read_facts",
            canonical(
                {
                    "snapshot": frozen["snapshot"],
                    "market": XYZ[0],
                    "ids": [alias],
                }
            ),
        )
    )["facts"][0]
    assert found["id"] == alias and found["formed"] <= query["end"]
    assert all(source in catalogue.identities for source in found["bars"])
    script = Script.model_validate(catalogue.resolve(raw))
    validate_frozen_script(script, frozen, XYZ[0], asof)
    masked, id_map = blind_brief(
        frozen,
        {
            "clock_origin": start,
            "secret": "fixture",
            "price_ticks": dict.fromkeys(XYZ, "1"),
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_scales": dict.fromkeys(XYZ, "1.10"),
        },
    )
    blind_catalogue = FrozenCatalogue(masked)
    view = blind_catalogue.brief()
    assert transport_json(FrozenCatalogue(json.loads(canonical(masked))).brief()) == (
        transport_json(view)
    )
    hidden = next(
        row
        for row in masked["markets"][XYZ[0]]["archived_candidates"]
        if id_map[row["id"]] == archived["id"]
    )
    assert hidden["known"] == asof - start and hidden["archive_start"] == 0
    listed = json.loads(
        blind_catalogue.call(
            "list_facts",
            canonical(query | {"snapshot": masked["snapshot"], "start": 0, "end": 30 * MINUTE}),
        )
    )
    assert any(
        row.startswith(blind_catalogue.aliases[hidden["id"]] + "\t") for row in listed["rows"]
    )


def test_first_view_includes_every_current_and_prior_intraday_candidate():
    day = date(2026, 11, 6)
    start, asof = ny_at(day, 2, 30), ny_at(day, 10)
    origin = start + 15 * MINUTE
    rows = [
        bar(t, opening="110", high="112", low="109", close="110", known=asof)
        if origin <= t < origin + 15 * MINUTE
        else bar(t, known=asof)
        for t in range(start, asof, MINUTE)
    ]
    frozen = brief(rows, XYZ, asof, [[start, asof]], "fixture", brief_profile="market_header_v1")
    data = frozen["markets"][XYZ[0]]
    earlier_gap = next(
        row
        for row in data["archived_candidates"]
        if row["frame"] == "5" and row["kind"] == "gap_up"
    )
    assert earlier_gap not in data["candidates"] and earlier_gap["archive_start"] == start
    catalogue = FrozenCatalogue(frozen)
    view = catalogue.brief()["markets"][XYZ[0]]
    delivered = {
        line.split("\t", 1)[0]
        for group in view["candidate_details"].values()
        for line in group["rows"]
    }
    scopes = [row for row in data["archive_inventory"] if row["frame"] in ("5", "15")]
    assert {(row["frame"], row["name"]) for row in scopes} == {
        (frame, name) for frame in ("5", "15") for name in ("london", "am")
    }
    assert catalogue.aliases[earlier_gap["id"]] in delivered
    assert {
        catalogue.aliases[row["id"]]
        for row in data["archived_candidates"]
        if row["frame"] in ("5", "15")
    } <= delivered
    assert catalogue.resolve(
        {
            "snapshot": frozen["snapshot"],
            "mode": "no_trade",
            "thesis": "Earlier formation was part of the initial delivery.",
            "refs": [catalogue.aliases[earlier_gap["id"]]],
            "expires": asof + MINUTE,
        }
    )["refs"] == [earlier_gap["id"]]
