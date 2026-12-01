"""Lossless bounded Unicode pages, with identity and complete-set verification."""

import hashlib
import json

PAGE_BYTES = 5000


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def page_value(value, index):
    raw = canonical(value)
    parts = []
    start = 0
    while start < len(raw):
        end = min(start + PAGE_BYTES, len(raw))
        while end < len(raw) and raw[end] & 0xC0 == 0x80:
            end -= 1
        parts.append(raw[start:end].decode("utf-8"))
        start = end
    if type(index) is not int or not 0 <= index < len(parts):
        raise ValueError("page index outside complete frozen value")
    return {
        "schema_version": "ict_complete_page_v1",
        "value_sha256": hashlib.sha256(raw).hexdigest(),
        "page_index": index,
        "page_count": len(parts),
        "value_bytes": len(raw),
        "page_sha256": hashlib.sha256(parts[index].encode()).hexdigest(),
        "text": parts[index],
        "instruction": "Exact JSON fragment, not a summary. Read every page in order and concatenate text to recover complete JSON. A partial set does not authorize source citations.",
    }


def rebuild_value(pages):
    if not pages:
        raise ValueError("empty page set")
    first = pages[0]
    if len(pages) != first["page_count"] or sorted(p["page_index"] for p in pages) != list(
        range(len(pages))
    ):
        raise ValueError("incomplete or duplicate page set")
    ordered = sorted(pages, key=lambda p: p["page_index"])
    for p in ordered:
        if (
            any(p[key] != first[key] for key in ("value_sha256", "page_count", "value_bytes"))
            or hashlib.sha256(p["text"].encode()).hexdigest() != p["page_sha256"]
        ):
            raise ValueError("mixed or damaged page set")
    raw = "".join(p["text"] for p in ordered).encode("utf-8")
    if len(raw) != first["value_bytes"] or hashlib.sha256(raw).hexdigest() != first["value_sha256"]:
        raise ValueError("reassembled value identity differs")
    return json.loads(raw)
