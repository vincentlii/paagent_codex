"""Complete local provider-to-P2 receipt path for conditional confirmations."""

import json
from dataclasses import replace
from datetime import date

from pa_agent.ict_bot.playbook.execution_service import Approval, ForwardReceiptSource
from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.model import PROTOCOL, ApprovedModel, Batch, runtime_identity
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import PAPER_RECOVERY_ONLY, Quote
from pa_agent.ict_bot.playbook.runner import digest
from pa_agent.ict_bot.playbook.supervisor import approved_session_root, session_settings
from pa_agent.ict_bot.research_batch import state_identity
from pa_agent.ict_bot.research_budget import HISTORY_SHA256
from pa_agent.ict_bot.wake import WakePolicy, WakeStore
from tests.unit.test_ict_playbook_p0 import fixture_release
from tests.unit.test_ict_scenarios import scenario_inputs


def test_confirmed_provider_receipt_waits_for_host_and_carries_native_withdrawal(tmp_path):
    day = date(2026, 11, 4)
    start = ny_at(day, 9, 30)
    rows, config, _, envelope = scenario_inputs()
    opening, trigger = start + 45 * MINUTE, start + 65 * MINUTE
    rows = [
        replace(bar, start=bar.start + start, end=bar.end + start, known=bar.known + start)
        for bar in rows
    ]
    budget, paper = tmp_path / "budget", tmp_path / "paper"
    WakeStore(budget / "observations.sqlite", "engineering", WakePolicy())
    settings = {
        "engine": "scenario_v1",
        "confirmation_policy": "trigger_snapshot_v1",
        "teaching": "engineering fixture",
        "cost_policy": {},
        "risk": {"risk_cash": "170", "max_loss_cash": "340"},
        "calendar": {
            "source": "engineering",
            "verified_at": day.isoformat(),
            "days": {
                day.isoformat(): {
                    "opening": opening,
                    "flatten": start + 100 * MINUTE,
                    "sessions": [[start, start + 120 * MINUTE]],
                },
            },
        },
    }
    fixture_release(settings, budget, protocol=PROTOCOL)
    manifest, _ = session_settings(settings, day.isoformat())
    root = approved_session_root(paper, settings["release"]["release_id"])
    root.mkdir(parents=True)
    host = Host(
        root / f"session-{day.isoformat()}.sqlite",
        manifest,
        opening=opening,
        teaching=settings["teaching"],
        max_tasks=2,
    )
    host.observe_calendar(
        {
            "ready": True,
            "missing_sources": [],
            "events": [],
            "start": start,
            "end": start + 120 * MINUTE,
            "expires": start + 120 * MINUTE,
            "sources": [{"source": name, "known": opening} for name in ("bls", "bea", "fed")],
        },
        now=opening,
    )
    quote = Quote.model_validate(
        config["quotes"][0]
        | {
            "known": opening,
            "expires": start + 100 * MINUTE,
        }
    )
    host.ingest([bar for bar in rows if bar.known <= opening], quote, now=opening)
    host.step(opening)
    task, packet = host.claim(now=opening + 1)
    anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    scenario = envelope["script"]["scenarios"][0]
    scenario |= {
        "structure_ref": anchor,
        "arm_start": start + scenario["arm_start"],
        "arm_end": start + scenario["arm_end"],
        "confirm_by_llm": True,
        "invalidation": [{"pred": "close_beyond", "side": "up", "level": {"value": "130"}}],
    }
    for process in scenario["process"]:
        if process["refs"]:
            process["refs"] = [anchor]
    answer = [
        envelope["script"]
        | {
            "snapshot": packet["brief"]["snapshot"],
            "refs": [anchor],
            "expires": start + envelope["script"]["expires"],
        }
    ]
    now = [opening + 2]
    batch = Batch(
        protocol=PROTOCOL,
        approved_for_execution=True,
        batch_id="confirmation",
        state_sha256=state_identity(paper),
        budget_root_sha256=state_identity(budget),
        profile_sha256=digest(settings),
        runtime_sha256=runtime_identity(),
        history_sha256=HISTORY_SHA256,
        model="fixture",
        starts_ms=opening,
        ends_ms=start + 100 * MINUTE,
        max_tasks=2,
        max_input_bytes=250000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=30,
    )

    def send(*_args):
        return {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": json.dumps(answer[0])},
                    ],
                }
            ],
        }

    model = ApprovedModel(batch, paper, budget, settings, "fixture", now=lambda: now[0], send=send)
    result = model(packet)
    assert result.raw is not None and result.failure is None
    host.receive(task, delivered=now[0] + 1, raw=result.raw)
    now[0] = trigger
    host.ingest([bar for bar in rows if bar.known <= now[0]], None, now=now[0])
    report = host.step(now[0])
    confirm_task, confirm_packet = host.claim(now=now[0] + 1)
    answer[0] = confirm_packet["confirmation"]
    now[0] += 10_000
    result = model(confirm_packet)
    assert result.raw is not None and result.failure is None
    host.receive(confirm_task, delivered=now[0] + 1, raw=result.raw)
    approval = Approval.model_validate(
        {
            "policy": {
                "account": "0x" + "a" * 40,
                "market": XYZ[0],
                "network": "testnet",
                "max_notional": "10000",
                "risk_cash": "170",
                "max_account_age_ms": 5000,
            },
            "signer": "0x" + "b" * 40,
            "asset": 110000,
            "owner_root_sha256": "a" * 64,
            "batch_sha256": digest(batch.model_dump()),
            "task": confirm_task,
            "entry_until": batch.ends_ms,
            "approved_for_exchange": False,
        }
    )
    receipts = ForwardReceiptSource(approval, paper, settings, batch, budget)
    assert receipts.read(now[0] + 1) is None
    host.step(now[0] + 1)
    receipt = receipts.read(now[0] + 1)
    assert receipt.task == confirm_task and receipt.script.entry == 106
    assert receipt.delivered == now[0] + 1
    host.observe_entry_gate(PAPER_RECOVERY_ONLY, now=now[0] + 2, before_advance=True)
    assert receipts.read(now[0] + 2) is None
    now[0] = start + 80 * MINUTE
    host.ingest([bar for bar in rows if bar.known <= now[0]], None, now=now[0])
    report = host.step(now[0])
    (invalid,) = [
        event for event in report["events"] if event["event"] == "confirmed_entry_invalidated"
    ]
    assert receipts.read(now[0]) is None
    assert receipts.withdrawal(confirm_task, receipt.script.expires, now[0]) == {
        "known": now[0],
        "source": invalid["id"],
        "reason": "declared_invalidation",
    }
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.execution_service import EntryWithdrawalSource, ExecutionService

    withdrawals = EntryWithdrawalSource(paper, settings)
    requests = []
    intent = {
        "id": "engineering-owned-intent",
        "state": "submitted",
        "plan": {"source_task": confirm_task, "script": receipt.script.model_dump()},
    }

    def unavailable():
        raise OSError("engineering market observation unavailable")

    native = SimpleNamespace(
        source=SimpleNamespace(market_data=unavailable),
        ledger=SimpleNamespace(
            current=lambda: intent,
            request_entry_withdrawal=lambda identity, **evidence: requests.append(
                (identity, evidence)
            ),
        ),
        step=lambda *_args, **_kwargs: {"state": "managing"},
    )
    service = ExecutionService(
        native,
        None,
        approval,
        None,
        paused=lambda: False,
        now=lambda: now[0],
        withdrawals=withdrawals,
    )
    assert service.poll()["state"] == "managing"
    assert requests == [
        (
            intent["id"],
            {
                "known": now[0],
                "source": invalid["id"],
                "reason": "declared_invalidation",
            },
        )
    ]
