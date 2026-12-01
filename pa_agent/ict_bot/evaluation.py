"""Compatibility entry for the retired retrospective model launcher."""

from __future__ import annotations

import argparse
from pathlib import Path

from pa_agent.ict_bot.delivery import POLICIES, TRANSPORTS
from pa_agent.ict_bot.study import CATALOG, SOURCE

RETIRED = (
    "legacy retrospective model diagnostics are retired; "
    "use the approved playbook research route and retain original diagnostic records"
)


def diagnose(payload, root, config, *, catalog_path=CATALOG, source_root=SOURCE):
    """Keep the original API shape and reject before opening data or allocating an attempt."""
    raise ValueError(RETIRED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--codex-home", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument(
        "--knowledge-delivery",
        choices=POLICIES,
        default="full_research_v1",
    )
    parser.add_argument(
        "--evidence-transport",
        choices=TRANSPORTS,
        default="code_mode_pages_v1",
    )
    parser.parse_args()
    parser.error(RETIRED)


if __name__ == "__main__":
    main()
