"""Validate the exact-host allowlist before installing the isolated proxy."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def read_allowed_domains(path: Path) -> tuple[str, ...]:
    with path.open("rb") as handle:
        raw = handle.read(16385)
    if len(raw) > 16384:
        raise ValueError("egress allowlist is too large")
    domains = []
    for line in raw.decode("ascii").splitlines():
        host = line.strip()
        if not host or host.startswith("#"):
            continue
        labels = host.split(".")
        if (len(host) > 253 or len(labels) < 2 or not labels[-1][:1].isalpha()
                or not all(_LABEL.fullmatch(label) for label in labels)):
            raise ValueError("egress allowlist requires exact lowercase DNS hosts")
        if host in domains:
            raise ValueError("egress allowlist contains duplicate hosts")
        domains.append(host)
    if not 1 <= len(domains) <= 128:
        raise ValueError("egress allowlist requires 1 to 128 exact hosts")
    return tuple(domains)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domains", type=Path, required=True)
    args = parser.parse_args()
    try:
        domains = read_allowed_domains(args.domains)
    except (OSError, ValueError, UnicodeError):
        parser.exit(2, "Invalid egress allowlist; inspect local policy without publishing its contents.\n")
    print(json.dumps({"protocol": "codex_egress_v1", "exact_host_count": len(domains)}))


if __name__ == "__main__":
    main()
