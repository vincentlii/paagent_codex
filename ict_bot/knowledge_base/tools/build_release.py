"""Build the source-checked public-text pilot. No network or trading imports."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RELEASE_ID = "0.1.0-public-text"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def build() -> Path:
    dest = BASE / "releases" / RELEASE_ID
    if dest.exists():
        raise FileExistsError("Release exists; corrections require an explicitly new release")
    work = BASE / "work"
    inv = read_json(work / "official_inventory.json")
    anchors = read_json(work / "thread_anchors.json")
    evidence = read_json(work / "text_evidence.json")
    seed = read_json(work / "editorial_seed.json")
    threads = {r["thread_id"]: r for r in anchors["sources"]}
    sources = []
    for v in inv["videos"]:
        sources.append({
            "id": "src-yt-" + v["video_id"], "kind": "official_video",
            "url": v["source_url"], "author": v["author"], "title": v["title"],
            "channel_id": v["channel_id"], "video_id": v["video_id"],
            "publish_date_as_returned": v["publish_date"],
            "upload_date_as_returned": v["upload_date"],
            "duration_seconds_video_details": v["duration_seconds_video_details"],
            "duration_seconds_microformat": v["duration_seconds_microformat"],
            "is_unlisted": v["is_unlisted"], "caption_tracks": v["captions_metadata"],
            "retrieved_at": v["retrieved_at"], "response_sha256": v["response_sha256"],
            "response_archived": False, "body_status": "metadata_only",
            "transcript_status": "awaiting_user_export", "charts_status": "not_reviewed",
            "eligible_for_teaching": False, "method": v["method"],
        })
    for p in inv["playlists"]:
        sources.append({
            "id": "src-playlist-" + p["playlist_id"], "kind": "official_playlist",
            "url": p["source_url"], "title": p["title"], "author": "Frank369",
            "retrieved_at": p["retrieved_at"], "response_sha256": p["response_sha256"],
            "response_archived": False, "body_status": "catalog_only", "eligible_for_teaching": False,
            "members": [{"source_id": "src-yt-" + x["video_id"], "order": x["playlist_order_observed"],
                         "duration_as_displayed": x["duration_text"]} for x in p["videos"]],
        })
    titles = {
        "1746238304377311662": "90m / PCH-PCL / DOL-POI",
        "1765444308289913207": "Measure Orderflow By Looking At Time Cycles",
        "1841464680172126242": "Time Cycles & Market Swings",
        "1729966303320920202": "TAPDA — Time and PD Arrays Theory",
    }
    for tid, t in threads.items():
        sources.append({
            "id": "src-x-" + tid, "kind": "author_thread_archive",
            "url": "https://x.com/zeussy_mmxm/status/" + tid,
            "archive_url": t["archive_url"], "title": titles[tid],
            "author": "Zeussy" if tid != "1729966303320920202" else "Zeussy and Richthebull008",
            "version": "2023-11-public-thread" if tid.startswith("172") else "2024-public-thread",
            "original_body_access": "not_verified_directly",
            "body_status": "archive_text_read", "eligible_for_teaching": True,
            "retrieved_at": t["retrieved_at"], "response_sha256": t["response_sha256"],
            "response_archived": False,
            "published_at_utc_derived_from_id": datetime.fromtimestamp(
                ((int(tid) >> 22) + 1288834974657) / 1000, timezone.utc).isoformat(),
            "publication_time_method": "researcher_snowflake_decode_not_original_timestamp",
            "anchors": t["paragraphs"],
        })
    sources.extend([
        {"id":"src-x-1844676941535719516", "kind":"author_thread_search_index",
         "url":"https://x.com/zeussy_mmxm/status/1844676941535719516",
         "archive_url":"https://unrollnow.com/status/1844676941535719516",
         "title":"Utilizing Time Cycles To Find Trade Setups", "body_status":"search_index_partial",
         "eligible_for_teaching":False, "reason":"Full body and media not acquired; discovery only"},
        {"id":"src-site-dailyroadmap", "kind":"website_access_receipt", "url":"https://thedailyroadmap.com/",
         "body_status":"embedded_text_visibility_unverified", "eligible_for_teaching":False,
         "reason":"Account gate and unauthenticated UI teaching visibility unresolved"},
        {"id":"src-site-fou1", "kind":"website_access_receipt", "url":"https://thematrixunlocked.co/fou1",
         "body_status":"redirect_to_marketing_shell", "eligible_for_teaching":False,
         "reason":"No teaching body acquired"},
        {"id":"src-channel-frank369", "kind":"official_channel", "url":inv["channel_url"],
         "channel_id":inv["channel_id"], "body_status":"identity_metadata_only", "eligible_for_teaching":False},
    ])
    media = []
    parent_reviewed = {"orderflow_continuation_20240305.jpg", "orderflow_reversal_20240229.jpg",
                       "tapda_range.jpg", "tapda_3pm3am.jpg", "marketswings_schedule.png",
                       "cycles90_am1.jpg", "cycles90_pm1.jpg"}
    covers = {"cycles90_intro.jpg", "cycles90_pdfclaim.jpg", "marketswings_chart.jpg"}
    for m in sorted(evidence["media_matches"], key=lambda r: r["local_path"]):
        name = Path(m["local_path"]).name
        role = "cover_or_promotional" if name in covers else (
            "diagram_or_schedule" if name.startswith("marketswings_") else "historical_chart_illustration")
        media.append({"id":"media-" + Path(name).stem.replace("_", "-"), "url":m["url"],
                      "source_ids":["src-x-" + t for t in m["thread_ids"]], "post_ids":m["post_ids"],
                      "sha256":m["sha256"], "bytes":m["bytes"], "role":role,
                      "visual_review":"viewed_by_evidence_researcher",
                      "parent_visual_review":name in parent_reviewed,
                      "raw_ohlc_verified":False, "redistributed":False})
    media_by_name = {Path(m["local_path"]).name: next(x for x in media if x["sha256"] == m["sha256"])
                     for m in evidence["media_matches"]}
    knowledge = []
    for row in seed["knowledge"]:
        r = {k:v for k,v in row.items() if k not in {"thread_id", "post_ids"}}
        r.update({"revision":1, "source_refs":[{"source_id":"src-x-" + row["thread_id"],
                   "post_id":p} for p in row["post_ids"]], "review_status":"checked_against_archive_text",
                  "limits_are_editorial":True, "trade_rule_complete":False})
        knowledge.append(r)
    cases = []
    for row in seed["cases"]:
        r = {k:v for k,v in row.items() if k not in {"thread_id", "post_id", "image_file"}}
        r.update({"revision":1, "kind":"author_retrospective_chart_illustration",
                  "source_refs":[{"source_id":"src-x-" + row["thread_id"], "post_id":row["post_id"]}],
                  "media_id":media_by_name[row["image_file"]]["id"], "market_known_at":None,
                  "annotation_known_at":None, "actual_fills_verified":False, "replay_ready":False,
                  "entry":None, "stop":None, "target":None})
        cases.append(r)
    dest.mkdir(parents=True)
    for name, rows in [("sources",sources), ("knowledge",knowledge), ("cases",cases), ("media",media)]:
        write_jsonl(dest / (name + ".jsonl"), rows)
    (dest / "course_catalog.json").write_text(json.dumps(inv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    docs = BASE / "work" / "release_docs"
    for p in docs.glob("*.md"):
        (dest / p.name).write_bytes(p.read_bytes())
    counts = {"sources":len(sources), "knowledge":len(knowledge), "cases":len(cases), "media":len(media),
              "official_videos":len(inv["videos"]), "official_playlists":len(inv["playlists"]),
              "archive_threads_read":len(threads), "transcripts_acquired":0,
              "complete_teaching_models":0, "replay_ready_cases":0}
    manifest = {"release_id":RELEASE_ID, "schema_version":"zeussy_kb_pilot_v1",
                "created_at":datetime.now(timezone.utc).isoformat(), "research_date":"2026-10-27",
                "status":"partial_research", "decision_ready":False, "core_teaching_complete":False,
                "counts":counts, "review":"researcher extraction plus parent source/selected-image check; not independent expert approval",
                "input_digests":{p.name:digest(p.read_bytes()) for p in [work/"official_inventory.json",
                  work/"thread_anchors.json",work/"text_evidence.json",work/"editorial_seed.json"]},
                "members":[{"path":p.name,"bytes":p.stat().st_size,"sha256":digest(p.read_bytes())}
                           for p in sorted(dest.iterdir()) if p.is_file()]}
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    package = dest.parent / (RELEASE_ID + ".zip")
    with zipfile.ZipFile(package, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(dest.iterdir()):
            if p.is_file():
                archive.write(p, RELEASE_ID + "/" + p.name)
    package.with_suffix(package.suffix + ".sha256").write_text(digest(package.read_bytes()) + "  " + package.name + "\n", encoding="ascii")
    print(json.dumps({"release":str(dest), "counts":counts}, ensure_ascii=True))
    return dest


if __name__ == "__main__":
    build()
