"""Outcome research retains each original snapshot and its scoped references."""

import json
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.model import tool_dialogue
from pa_agent.ict_bot.playbook.process_reviews import HypothesisDrafts
from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, brief, digest, transport_json
from tests.unit.test_ict_cli_transport import setup
from tests.unit.test_ict_scenarios import scenario_inputs


def requests(tmp_path, *, cli=False):
    from pa_agent.ict_bot.playbook.review_catalogue import case_context, outcome_request

    batch, _, _ = setup(tmp_path)
    batch = batch.model_copy(
        update={"transport": batch.transport if cli else None, "max_input_bytes": 500000}
    )
    bars, config, frozen, _ = scenario_inputs()
    later = brief(bars, config["markets"], 60 * 60000, config["sessions"], "later-frozen")
    packets = [
        {
            "brief": snapshot,
            "teaching": "原教学及全部条件" * 20,
            "contract": MODEL_CONTRACT,
            "wake": "opening",
            "deadline": snapshot["asof"] + 60000,
        }
        for snapshot in (frozen, later)
    ]
    cases = [
        case_context(
            digest({"case": index}),
            packet,
            {
                "snapshot": packet["brief"]["snapshot"],
                "mode": "no_trade",
                "thesis": f"original-{index}",
                "refs": [],
                "expires": packet["deadline"],
            },
        )
        for index, packet in enumerate(packets)
    ]
    packet, request = outcome_request(
        batch, packets[0], cases, {"basis": "modeled_paper_only", "process": []}, HypothesisDrafts
    )
    return batch, packet, request, cases


def test_outcome_tools_resolve_both_snapshots_and_deliver_complete_original_context(tmp_path):
    from pa_agent.ict_bot.playbook.review_catalogue import catalogue_for

    batch, packet, request, cases = requests(tmp_path)
    body = json.loads(request["input"])
    assert body["teaching"] == "原教学及全部条件" * 20
    assert [row["first_decision"]["thesis"] for row in body["review_cases"]] == [
        "original-0",
        "original-1",
    ]
    catalogue = catalogue_for(packet, request)
    for case in cases:
        original = case["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]
        alias = FrozenCatalogue(case["brief"]).aliases[original["id"]]
        value = json.loads(
            catalogue.call(
                "read_facts",
                transport_json(
                    {
                        "snapshot": case["brief"]["snapshot"],
                        "market": "xyz:XYZ100",
                        "ids": [alias],
                    }
                ),
            )
        )
        assert value["snapshot"] == case["brief"]["snapshot"]
        assert Decimal(value["facts"][0]["c"]) == original["c"]
        index = next(row for row in body["review_cases"] if row["case_id"] == case["case_id"])
        pages = [
            json.loads(
                catalogue.call(
                    "read_review_case",
                    transport_json(
                        {
                            "case_id": case["case_id"],
                            "page": page,
                        }
                    ),
                )
            )
            for page in range(index["pages"])
        ]
        text = "".join(page["text"] for page in pages)
        assert digest(text) == index["context_sha256"]
        full = json.loads(text)
        assert full["decision_contract"] == MODEL_CONTRACT
        assert full["brief"] == FrozenCatalogue(case["brief"]).brief()
        assert full["first_decision"]["thesis"] == case["decision"]["thesis"]
    arguments = transport_json(
        {
            "snapshot": cases[0]["brief"]["snapshot"],
            "market": "xyz:XYZ100",
            "ids": [
                FrozenCatalogue(cases[0]["brief"]).aliases[
                    cases[0]["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]["id"]
                ]
            ],
        }
    )
    for _ in range(4):
        assert "error" not in json.loads(catalogue.call("read_facts", arguments))
    with pytest.raises(ValueError, match="attempt budget"):
        catalogue.call("read_facts", arguments)

    sent = []

    def send(outgoing, _timeout, _key):
        sent.append(outgoing)
        if len(sent) == 1:
            output = [
                {
                    "type": "function_call",
                    "call_id": f"read-{i}",
                    "name": "read_facts",
                    "arguments": transport_json(
                        {
                            "snapshot": case["brief"]["snapshot"],
                            "market": "xyz:XYZ100",
                            "ids": [
                                FrozenCatalogue(case["brief"]).aliases[
                                    case["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]["id"]
                                ]
                            ],
                        }
                    ),
                }
                for i, case in enumerate(cases)
            ]
        else:
            facts = [
                json.loads(row["output"])
                for row in outgoing["input"]
                if row.get("type") == "function_call_output"
            ]
            assert len({row["snapshot"] for row in facts}) == 2
            output = [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": '{"hypotheses":[]}'}],
                }
            ]
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            "output": output,
        }

    result = tool_dialogue(
        batch,
        packet,
        request,
        deadline=packet["deadline"],
        api_key="fixture",
        now=lambda: batch.starts_ms,
        send=send,
        resolve_output=lambda raw, _cat: HypothesisDrafts.model_validate(raw).model_dump(),
    )
    assert result.raw == {"hypotheses": ()} and result.usage["total_tokens"] == 220


def test_review_context_cannot_be_changed_or_granted_to_a_process_call(tmp_path):
    from copy import deepcopy

    from pa_agent.ict_bot.playbook.review_catalogue import catalogue_for

    _, packet, request, _ = requests(tmp_path)
    altered = deepcopy(packet)
    altered["review_cases"][1]["decision"]["thesis"] = "rewritten after freeze"
    with pytest.raises(ValueError, match="review"):
        catalogue_for(altered, request)
    wrong = deepcopy(request)
    wrong["text"]["format"]["name"] = "ict_process_assessment"
    with pytest.raises(ValueError, match="review"):
        catalogue_for(packet, wrong)
    catalogue = catalogue_for(packet, request)
    with pytest.raises(ValueError, match="review evidence request"):
        catalogue.call(
            "read_facts",
            transport_json({"snapshot": "unregistered", "market": "xyz:XYZ100", "ids": ["F1"]}),
        )


def test_inline_outcome_includes_all_complete_case_views(tmp_path):
    from pa_agent.ict_bot.playbook.review_catalogue import outcome_request

    batch, packet, _, cases = requests(tmp_path)
    _, request = outcome_request(
        batch, packet, cases, {"basis": "modeled_paper_only"}, HypothesisDrafts, tools=False
    )
    assert request["tools"] == []
    body = json.loads(request["input"])
    assert len(body["review_cases"]) == 2
    for case, delivered in zip(cases, body["review_cases"], strict=True):
        assert delivered["brief"] == json.loads(transport_json(case["brief"]))
        assert delivered["decision_contract"] == MODEL_CONTRACT
        assert delivered["first_decision"] == json.loads(transport_json(case["decision"]))


def test_private_values_cannot_hide_in_later_case_context_or_tool_output(tmp_path):
    from copy import deepcopy

    from pa_agent.ict_bot.playbook.review_catalogue import catalogue_for, outcome_request

    batch, original, _, cases = requests(tmp_path)
    privacy = [
        {
            "secrets": ["actual-original-host-secret"],
            "dates": ["2023-01-04"],
            "clocks": [1672920000000],
        }
    ]
    original["review_privacy"] = privacy
    leaked = deepcopy(cases)
    leaked[1]["context"]["hidden_note"] = "actual-original-host-secret"
    with pytest.raises(ValueError, match="private clock, date or secret"):
        outcome_request(batch, original, leaked, {}, HypothesisDrafts)
    packet, request = outcome_request(batch, original, cases, {}, HypothesisDrafts)
    catalogue = catalogue_for(packet, request)
    catalogue.contexts[cases[1]["case_id"]] = "original clock 1672920000000"
    with pytest.raises(ValueError, match="private clock, date or secret"):
        catalogue.call(
            "read_review_case", transport_json({"case_id": cases[1]["case_id"], "page": 0})
        )
    later = catalogue.catalogues[cases[1]["brief"]["snapshot"]]
    identity = cases[1]["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]["id"]
    later.facts[identity]["host_note"] = "2023-01-04"
    with pytest.raises(ValueError, match="private clock, date or secret"):
        catalogue.call(
            "read_facts",
            transport_json(
                {
                    "snapshot": cases[1]["brief"]["snapshot"],
                    "market": "xyz:XYZ100",
                    "ids": [later.aliases[identity]],
                }
            ),
        )


@pytest.mark.parametrize("truncate", [False, True])
def test_cli_multi_snapshot_receipts_bind_complete_delivered_case_pages(tmp_path, truncate):
    import subprocess
    from pathlib import Path

    from pa_agent.ict_bot.playbook.cli_transport import Gateway, cli_dialogue

    batch, packet, request, cases = requests(tmp_path, cli=True)

    def run(command, **kwargs):
        folder = Path(kwargs["cwd"])
        binding = json.loads((folder / "input.json").read_bytes())
        assert binding["review_cases"] == json.loads(transport_json(cases))
        gateway = Gateway(binding, folder / "audit.json")
        events = []

        def receipt(name, arguments, body, *, structured=None):
            result = {"content": [{"type": "text", "text": body}]}
            if structured is not None:
                result["structured_content"] = structured
            events.append(
                {
                    "type": "item.completed",
                    "item": {
                        "id": f"read-{len(events)}",
                        "type": "mcp_tool_call",
                        "server": "ict_playbook",
                        "tool": name,
                        "arguments": arguments,
                        "status": "completed",
                        "error": None,
                        "result": result,
                    },
                }
            )

        context = gateway.context(binding["request_sha256"])
        receipt(
            "get_context",
            {"request_sha256": binding["request_sha256"]},
            json.dumps(context),
            structured=context,
        )
        for case in binding["review_cases"]:
            fact = case["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]
            alias = FrozenCatalogue(case["brief"]).aliases[fact["id"]]
            arguments = {
                "snapshot": case["brief"]["snapshot"],
                "market": "xyz:XYZ100",
                "ids": [alias],
            }
            output = gateway.facts("read_facts", arguments)
            assert json.loads(output)["facts"][0]["c"] == fact["c"]
            receipt("read_facts", arguments, output)
        arguments = {"case_id": cases[1]["case_id"], "page": 0}
        output = gateway.facts("read_review_case", arguments)
        receipt("read_review_case", arguments, output[:-1] if truncate else output)
        (folder / "output.json").write_text('{"hypotheses":[]}', encoding="utf-8")
        events.append(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 300,
                    "cached_input_tokens": 100,
                    "output_tokens": 30,
                },
            }
        )
        return subprocess.CompletedProcess(
            command, 0, "\n".join(json.dumps(event) for event in events), ""
        )

    result = cli_dialogue(
        batch,
        packet,
        request,
        workspace=tmp_path / "outcome-job",
        deadline=packet["deadline"],
        now=lambda: batch.starts_ms,
        process_runner=run,
        resolve_output=lambda raw, _catalogue: HypothesisDrafts.model_validate(raw).model_dump(),
    )
    if truncate:
        assert result.raw is None and result.failure == "cli_evidence_incomplete"
    else:
        assert result.raw == {"hypotheses": ()} and result.failure is None
        assert result.audit["evidence"]["context_reads"] == 1
    assert result.usage["total_tokens"] == 330
