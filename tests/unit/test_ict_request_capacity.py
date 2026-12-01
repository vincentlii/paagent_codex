"""Complete input stays intact while each approved byte budget remains binding."""

import json

import pytest

from pa_agent.ict_bot.playbook.compact import PROTOCOL as TOOLS_PROTOCOL
from pa_agent.ict_bot.playbook.model import Batch, tool_request
from pa_agent.ict_bot.playbook.playbook_market import XYZ
from pa_agent.ict_bot.playbook.replay_model import ReplayBatch
from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, brief, transport_json
from tests.unit.test_ict_playbook_p0 import inputs
from tests.unit.test_ict_reasoning import batch_values


@pytest.mark.parametrize("historical", [False, True])
def test_complete_input_above_old_candidate_limit_has_an_explicit_bounded_route(historical):
    values = batch_values() | {"protocol": TOOLS_PROTOCOL, "max_input_bytes": 1_000_000}
    if historical:
        values = {
            key: value
            for key, value in values.items()
            if key
            not in (
                "protocol",
                "state_sha256",
                "budget_root_sha256",
                "profile_sha256",
                "history_sha256",
                "max_tasks",
            )
        } | {
            "cohort": "a" * 64,
            "root_sha256": "b" * 64,
            "case_ids": ("c" * 64,),
            "max_daily_calls": 1,
            "max_daily_tokens": 1000,
        }
    schema = ReplayBatch if historical else Batch
    batch = schema.model_validate(values)
    rows, manifest, answer = inputs()
    frozen = brief(rows, XYZ, answer["asof"], manifest["sessions"], "capacity-fixture")
    teaching = "完整知识与反证。" * 25_000
    payload = {"brief": frozen, "teaching": teaching, "wake": "opening", "deadline": 60_000}
    request = tool_request(batch, payload, MODEL_CONTRACT)
    assert 500_000 < len(transport_json(request).encode()) < batch.max_input_bytes
    assert json.loads(request["input"])["teaching"] == teaching
    old = schema.model_validate(values | {"max_input_bytes": 500_000})
    with pytest.raises(ValueError, match="exceeds approved size"):
        tool_request(old, payload, MODEL_CONTRACT)
    assert old.model_dump()["max_input_bytes"] == 500_000
    with pytest.raises(ValueError):
        schema.model_validate(values | {"max_input_bytes": 1_000_001})


def test_legacy_forward_input_limit_and_original_identity_are_preserved():
    values = batch_values() | {"max_input_bytes": 250_000}
    assert Batch.model_validate(values).model_dump() == values
    with pytest.raises(ValueError, match="scope"):
        Batch.model_validate(values | {"max_input_bytes": 250_001})
