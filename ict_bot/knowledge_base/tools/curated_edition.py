"""Compatibility CLI for the runtime-owned curated teaching reader."""

import argparse
import json
from pathlib import Path

from pa_agent.ict_bot.curated import read_edition, validate_edition


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate", "read"])
    parser.add_argument("--edition", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    objects = parser.add_mutually_exclusive_group()
    objects.add_argument("--case")
    objects.add_argument("--condition")
    objects.add_argument("--unit")
    objects.add_argument("--concept")
    args = parser.parse_args()
    if args.command == "validate":
        result = validate_edition(args.edition, source_root=args.source)
    else:
        result = read_edition(
            args.edition,
            source_root=args.source,
            case_id=args.case,
            condition_id=args.condition,
            unit_id=args.unit,
            concept_id=args.concept,
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
