import copy

import pytest

from pa_agent.ict_bot.delivery import build_claim_projection, restore_claim_projection


def source():
    claims = [
        {
            "id": "X01",
            "known_claims": ["known"],
            "unknown_claims": ["unknown"],
            "status": "open",
            "extra": "source only",
        }
    ]
    catalog = {
        "models": ["unchanged"],
        "claim_links": [
            {
                "id": "X01",
                "known_claims": ["known"],
                "unknown_claims": ["different scope"],
                "source_status": "open",
                "case_ids": ["C01"],
                "usage_policy": "Keep full prerequisite",
            },
            {"id": "X02", "known_claims": ["unmatched source"], "other": None},
        ],
    }
    return catalog, claims


def test_projection_roundtrip_keeps_unique_restrictions_and_never_mutates_source():
    catalog, claims = source()
    original = copy.deepcopy((catalog, claims))
    result = build_claim_projection(catalog, claims)
    assert result["claim_links"][0]["shared_field_names"] == ["known_claims"]
    assert result["claim_links"][0]["retained_fields"]["unknown_claims"] == ["different scope"]
    assert result["claim_links"][1]["source_claim_id"] is None
    assert restore_claim_projection(result, claims) == catalog
    assert (catalog, claims) == original


@pytest.mark.parametrize(
    "change", ["source_drift", "duplicate_field", "collision", "missing_field", "link_drift"]
)
def test_projection_rejects_drift_or_ambiguous_reconstruction(change):
    catalog, claims = source()
    projection = build_claim_projection(catalog, claims)
    row = projection["claim_links"][0]
    if change == "source_drift":
        claims[0]["status"] = "resolved"
    elif change == "duplicate_field":
        row["shared_field_names"] *= 2
    elif change == "collision":
        row["retained_fields"]["known_claims"] = ["fabricated"]
    elif change == "missing_field":
        row["shared_field_names"] = ["not_in_source"]
    else:
        row["retained_fields"]["usage_policy"] = "omit prerequisite"
    with pytest.raises(ValueError):
        restore_claim_projection(projection, claims)


def test_equal_but_different_json_types_are_not_deduplicated():
    catalog, claims = source()
    catalog["claim_links"][0]["flag"] = 1
    claims[0]["flag"] = True
    projection = build_claim_projection(catalog, claims)
    assert "flag" not in projection["claim_links"][0]["shared_field_names"]
    assert restore_claim_projection(projection, claims) == catalog
