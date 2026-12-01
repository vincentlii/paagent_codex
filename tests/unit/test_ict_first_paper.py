"""The approved first Paper allowance survives restart as two named slots."""

import sqlite3
from contextlib import closing

import pytest

from pa_agent.ict_bot.playbook import first_paper


def test_grant_cannot_move_reset_or_claim_an_extra_task(tmp_path):
    original = tmp_path / "ict-study"
    original.mkdir()
    budget = first_paper.budget_for(original, {first_paper.DAY: "2026-11-30"})
    budget.mkdir()
    path = budget / "observations.sqlite"
    first_paper.register(original, budget, "approved batch identity")
    with closing(sqlite3.connect(path)) as db, db:
        first_paper.require(db, "approved batch identity")
        assert first_paper.slot_for({"wake": "review:level"}) is None
        assert first_paper.slot_for({"wake": "opening", "management": {}}) is None
        assert first_paper.reserve(db, "confirmation", "early") == "first_paper_opening_required"
        assert first_paper.reserve(db, "opening", "o1") is None
    first_paper.register(original, budget, "approved batch identity")
    with closing(sqlite3.connect(path)) as db, db:
        assert first_paper.reserve(db, "opening", "o2") == "first_paper_slot_spent"
        assert first_paper.reserve(db, "confirmation", "c1") is None
        assert first_paper.reserve(db, "confirmation", "c2") == "first_paper_slot_spent"
    with pytest.raises(ValueError, match="first Paper grant already belongs"):
        first_paper.register(original, budget, "another batch")
    path.unlink()
    with pytest.raises(ValueError, match="first Paper ledger is missing"):
        first_paper.register(original, budget, "approved batch identity")
    assert not path.exists()
    assert not (original / "observations.sqlite").exists()
