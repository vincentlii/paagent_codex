"""Read current application scope without conferring knowledge or trading authority."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .curated import EDITION_MANIFEST, PARENT_MANIFEST

SUPPORT_SHA256 = "273486d6c9b57afeefddbc98489565e0ae9c374b4e7e3630bbb6b32d87c05e98"
GROUPS = ("units", "cases", "claims", "conditions", "concepts", "models", "scenarios", "management")


@dataclass(frozen=True)
class SupportScope:
    """Host-loaded immutable index. Reading a pointer is never reading its teaching."""

    sha256: str
    _json: str

    @classmethod
    def load(cls, path, *, expected_sha256=SUPPORT_SHA256):
        return cls.from_bytes(Path(path).read_bytes(), expected_sha256=expected_sha256)

    @classmethod
    def from_bytes(cls, raw, *, expected_sha256=SUPPORT_SHA256):
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("support scope identity mismatch")
        data = json.loads(raw)
        if (
            data.get("schema_version") != "ict_application_support_v1"
            or data.get("edition_manifest_sha256") != EDITION_MANIFEST
            or data.get("parent_manifest_sha256") != PARENT_MANIFEST
            or data.get("runtime_ready") is not False
            or data.get("trade_authorization") is not False
            or data.get("runtime_binding") != "pending_new_frozen_job_protocol"
        ):
            raise ValueError("invalid support scope authority or source identity")
        for group in GROUPS:
            records = data[group]
            if len({r["id"] for r in records}) != len(records):
                raise ValueError("duplicate support object")
        return cls(expected_sha256, raw.decode("utf8"))

    def freeze(self):
        return self._json

    def read(self, group, object_id):
        if group not in GROUPS:
            raise ValueError("object outside support scope")
        data = json.loads(self._json)
        record = next((r for r in data[group] if r["id"] == object_id), None)
        if record is None:
            raise ValueError("object outside support scope")
        return {
            "schema_version": "ict_application_support_read_v1",
            "support_sha256": self.sha256,
            "edition_manifest_sha256": data["edition_manifest_sha256"],
            "group": group,
            "record": record,
            "source_navigation_requests": (
                [{"unit_id": object_id}]
                if group == "units"
                else (
                    [{"case_id": object_id}]
                    if group == "cases"
                    else (
                        [{"condition_id": object_id}]
                        if group == "conditions"
                        else (
                            [{"concept_id": object_id}]
                            if group == "concepts"
                            else [
                                {"unit_id": u}
                                for u in record.get("source_definition", {}).get("unit_ids", [])
                            ]
                            + [
                                {"case_id": c}
                                for c in record.get("source_definition", {}).get("case_ids", [])
                            ]
                        )
                    )
                )
            ),
            "knowledge_content_loaded": False,
            "trade_authorization": False,
            "reading_policy": data["reading_policy"],
            "legacy_status_policy": data["legacy_status_policy"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", type=Path, required=True)
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--id", required=True)
    args = parser.parse_args()
    print(json.dumps(SupportScope.load(args.scope).read(args.group, args.id), ensure_ascii=False))


if __name__ == "__main__":
    main()
