import json

import pytest

from pa_agent.ict_bot.paging import page_value, rebuild_value


def test_utf8_pages_reassemble_exact_long_source_without_summary_or_unicode_damage():
    original = {"body": "前提、反证与修订🐉" * 9000, "facts": [{"close": "1.00000001"}]}
    first = page_value(original, 0)
    pages = [page_value(original, i) for i in range(first["page_count"])]
    assert len(pages) > 10
    assert all(len(json.dumps(p, ensure_ascii=False).encode()) < 12000 for p in pages)
    assert rebuild_value(pages) == original


def test_missing_duplicate_tampered_or_mixed_pages_cannot_prove_complete_delivery():
    original = {"body": "前提" * 9000}
    pages = [page_value(original, i) for i in range(page_value(original, 0)["page_count"])]
    for bad in (
        pages[:-1],
        [*pages, pages[0]],
        [pages[0] | {"text": "changed"}, *pages[1:]],
        [pages[0] | {"value_sha256": "bad"}, *pages[1:]],
    ):
        with pytest.raises(ValueError):
            rebuild_value(bad)
    for index in (-1, True, 99999):
        with pytest.raises(ValueError):
            page_value(original, index)
