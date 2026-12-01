"""Replay explicit constructed/assumption-labelled input; never call a model."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from pa_agent.ict_bot.simulation import Command, Plan, Simulation
from pa_agent.ict_bot.snapshot import Candle


def decimal_fields(value, fields):
    result = dict(value)
    for field in fields:
        if field in result and result[field] is not None:
            if not isinstance(result[field], str):
                raise TypeError("replay prices and fractions must be decimal strings")
            result[field] = Decimal(result[field])
    return result


def replay(document):
    if (
        set(document) != {"schema_version", "basis", "plan", "events"}
        or document["schema_version"] != "ict_replay_input_v1"
        or document["basis"]
        not in ("constructed_engineering_fixture", "historical_reconstruction_with_assumptions")
    ):
        raise ValueError("unsupported replay schema or evidence basis")
    if not isinstance(document["events"], list) or len(document["events"]) > 100_000:
        raise ValueError("replay events must be a bounded ordered list")
    simulation = Simulation(Plan(**decimal_fields(document["plan"], ("entry", "stop", "target"))))
    for event in document["events"]:
        if not isinstance(event, dict) or set(event) != {"kind", "value"}:
            raise ValueError("invalid replay event")
        if event["kind"] == "bar":
            simulation.advance(Candle.from_dict(event["value"]))
        elif event["kind"] == "command":
            simulation.queue(Command(**decimal_fields(event["value"], ("fraction", "new_stop"))))
        else:
            raise ValueError("unsupported replay event kind")
    return {
        "schema_version": "ict_replay_result_v1",
        "input_basis": document["basis"],
        "input_sha256": hashlib.sha256(
            json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest(),
        "simulation": simulation.to_dict(),
        "market_evidence": False,
        "model_called": False,
        "exchange_execution_enabled": False,
    }
