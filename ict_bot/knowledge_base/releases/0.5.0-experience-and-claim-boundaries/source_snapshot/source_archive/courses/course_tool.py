"""Offline course validation and explicit full-record reading. No model or trading calls."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


class CourseError(ValueError):
    pass


def check(value: bool, message: str) -> None:
    if not value:
        raise CourseError(message)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(root: Path, name: str):
    return json.loads((root / name).read_text(encoding="utf-8"))


def rows(root: Path, name: str) -> list[dict]:
    data = [json.loads(x) for x in (root / name).read_text(encoding="utf-8").splitlines()]
    ids = [x["id"] for x in data]
    check(len(ids) == len(set(ids)), "duplicate ID: " + name)
    return data


def member(root: Path, name: str) -> Path:
    relative = Path(name)
    check(not relative.is_absolute() and ".." not in relative.parts, "unsafe member path")
    path = (root / relative).resolve()
    check(path.is_relative_to(root.resolve()), "member leaves bundle")
    return path


def validate(root: Path) -> dict:
    manifest = load(root, "manifest.json")
    check(manifest["schema_version"] == "ict_cross_series_corpus_v2", "wrong schema")
    check(manifest["runtime_ready"] is False and manifest["official_audio_certified"] is False, "readiness overstated")
    names = [x["path"] for x in manifest["members"]]
    check(len(names) == len(set(names)), "duplicate manifest member")
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    check(actual == set(names) | {"manifest.json"}, "unlisted or missing files")
    for item in manifest["members"]:
        path = member(root, item["path"])
        check(path.stat().st_size == item["bytes"] and sha(path) == item["sha256"], "member mismatch: " + item["path"])
    lessons = rows(root, "lessons.jsonl")
    check([x["id"] for x in lessons] == [f"{s}{n:02d}" for s in ["AF","AP"] for n in range(1,16)], "lesson coverage/order mismatch")
    units = {x["id"]: x for x in rows(root, "knowledge.jsonl")}
    cases = {x["id"]: x for x in rows(root, "cases.jsonl")}
    frames = {x["id"]: x for x in rows(root, "frames.jsonl")}
    corrections = rows(root, "corrections.jsonl")
    sections = rows(root, "sections.jsonl")
    sources = {x["id"]: x for x in rows(root, "sources.jsonl")}
    known_episodes={x["id"] for x in lessons}
    for collection in [units.values(),cases.values(),frames.values(),corrections,sections]:
        check(all(x["lesson_id"] in known_episodes for x in collection), "record has unknown lesson")
        check(all(x["id"].startswith(x["lesson_id"]+"-") and x["episode"]==int(x["lesson_id"][2:]) for x in collection), "record identity differs from lesson")
    total_cues = 0
    for lesson in lessons:
        ep = lesson["episode"]
        lid = lesson["id"]
        check(lesson["audio_checked"] is False and lesson["runtime_ready"] is False, "lesson scope overstated")
        check(lesson["original_equivalence_certified"] is False, "original equivalence overstated")
        check(lesson["all_cues_read"] is True, "lesson text not reviewed")
        transcript = rows(root, lesson["transcript_path"])
        check([r["cue"] for r in transcript] == list(range(1, lesson["cue_count"] + 1)), "subtitle coverage mismatch")
        raw_source = sources[lid+"-SUB-ZH"]
        original = []
        for block in re.split(r"\r?\n\s*\r?\n", member(root,raw_source["path"]).read_text(encoding="utf-8-sig").strip()):
            lines = block.splitlines()
            start,end = lines[1].split(" --> ")
            original.append((int(lines[0]),start,end," ".join(lines[2:])))
        check(original == [(r["cue"],r["raw_start"],r["raw_end"],r["raw_text"]) for r in transcript], "indexed original differs from SRT")
        check(all(r["audio_checked"] is False for r in transcript), "transcript audio certification overstated")
        total_cues += len(transcript)
        cover = []
        for section in [s for s in sections if s["lesson_id"] == lid]:
            a, b = section["cue_range"]
            check(1 <= a <= b <= len(transcript), "bad section cue range")
            cover.extend(range(a, b + 1))
            check(section["raw_text"] == "\n".join(r["raw_text"] for r in transcript[a-1:b]), "section original differs")
            check(bool(section["body"]), "section lost teaching")
        check(cover == list(range(1, len(transcript) + 1)), "sections omit or duplicate cues")
        check({r["cue"] for r in transcript if r["timing_status"] == "invalid"} == set(lesson["invalid_cues"]), "timecode damage hidden")
        if lid.startswith("AP"):
            for suffix,status in [("X90","invalid"),("X91","ambiguous_fraction")]:
                expected={r["cue"] for r in transcript if r["timing_status"]==status}
                correction=next((x for x in corrections if x["id"]==lid+"-"+suffix),None)
                check((correction is None and not expected) or (correction is not None and set(correction["cues"])==expected), "automatic time correction cue indices differ")
        for unit in [x for x in units.values() if x["lesson_id"] == lid]:
            check(unit["body"] and unit["conditions"] and unit["misuse"] and unit["limits"], "unit lost context")
            check(unit["complete_trade_rule"] is False and unit["edition"] == manifest["release_id"], "unit promoted/mixed")
            check(set(unit["requires"]) <= units.keys(), "unknown prerequisite")
            check(set(unit["frame_ids"]) <= frames.keys(), "unknown unit frame")
            check(all(frames[f]["lesson_id"] == lid for f in unit["frame_ids"]), "unit frame belongs to another source")
            check(unit["source"] == lid+"-VIDEO-LOCAL", "unit source differs from lesson")
            check(set(unit["topics"]) <= load(root, "topic_index.json").keys(), "unknown topic")
            a, b = unit["cue_range"]
            check(1 <= a <= b <= len(transcript), "bad unit cue range")
    visited, active = set(), set()

    def visit(uid: str) -> None:
        check(uid not in active, "dependency cycle")
        if uid in visited:
            return
        active.add(uid)
        for parent in units[uid]["requires"]:
            visit(parent)
        active.remove(uid)
        visited.add(uid)

    for uid in units:
        visit(uid)
    lesson_by_ep = {x["id"]: x for x in lessons}
    for frame in frames.values():
        path = member(root, frame["path"])
        check(sha(path) == frame["sha256"], "frame digest mismatch")
        check(0 <= frame["video_time_ms"] < lesson_by_ep[frame["lesson_id"]]["duration_ms"], "frame outside video")
        check(frame["market_time_ms"] is None and frame["audio_checked"] is False, "frame authority overstated")
        check(frame["source"] in sources, "unknown frame source")
        check(frame["source"] == frame["lesson_id"]+"-VIDEO-LOCAL", "frame source differs from lesson")
    for case in cases.values():
        check(case["lesson_id"] in lesson_by_ep, "unknown case lesson")
        check(case["edition"] == manifest["release_id"], "mixed case edition")
        check(case["replay_ready"] is False and case["actual_trade_verified"] is False, "case promoted to verified trading")
        check(case["raw_ohlc_available"] is False, "case raw OHLC availability overstated")
        check(all(case[k] is None for k in ["market_symbol", "market_venue", "market_timeframe", "decision_cutoff_ms", "annotation_known_at_ms", "entry", "stop", "target"]), "unknown market/order facts invented")
        check(case["objects"] and case["sequence"] and case["alternative"] and case["limits"], "case lost context")
        check(set(case["knowledge_ids"]) <= units.keys() and set(case["frame_ids"]) <= frames.keys(), "unknown case reference")
        a,b = case["cue_range"]
        check(1 <= a <= b <= lesson_by_ep[case["lesson_id"]]["cue_count"], "bad case cue range")
        check(all(frames[f]["lesson_id"] == case["lesson_id"] for f in case["frame_ids"]), "case frame belongs to another source")
    for correction in corrections:
        check(correction["original_preserved"] is True, "original correction evidence lost")
        check(set(correction["frame_ids"]) <= frames.keys(), "unknown correction frame")
        check(correction["applied_to_raw"] is False, "raw subtitle changed")
        check(bool(correction["cues"]) and all(1<=cue<=lesson_by_ep[correction["lesson_id"]]["cue_count"] for cue in correction["cues"]), "bad correction cue range")
        check(all(frames[f]["lesson_id"] == correction["lesson_id"] for f in correction["frame_ids"]), "correction frame belongs to another source")
    for source in sources.values():
        if source.get("path"):
            check(sha(member(root, source["path"])) == source["sha256"], "raw source differs")
    relations = rows(root, "relations.jsonl")
    for relation in relations:
        check(relation["from"] in units and relation["to"] in units, "unknown relation endpoint")
        check(relation["basis"] in ["author_explicit", "researcher_organization"], "relation authority missing")
        check(bool(relation["explanation"]), "relation lacks explanation")
        check(relation["type"] in ["requires","supplements","constrains","contrasts","conflicts_unresolved"], "unknown relation type")
        if relation["type"] == "requires":
            check(relation["to"] in units[relation["from"]]["requires"], "prerequisite relation missing from read dependency")
    prerequisite_edges={(r["from"],r["to"]) for r in relations if r["type"]=="requires"}
    check(all((uid,parent) in prerequisite_edges for uid,u in units.items() for parent in u["requires"]), "read dependency missing relation")
    for topic, detail in load(root, "topic_index.json").items():
        check(set(detail["unit_ids"]) == {uid for uid, unit in units.items() if topic in unit["topics"]}, "topic index differs")
    routes = load(root, "reading_routes.json")
    check(routes["runtime_ready"] is False and routes["trade_authorization"] is False, "reading routes grant runtime authority")
    check(set(routes["common_unit_ids"]) <= units.keys(), "unknown common unit")
    check(len({r["id"] for r in routes["routes"]}) == len(routes["routes"]), "duplicate route ID")
    for route in routes["routes"]:
        check(set(route["unit_ids"]) <= units.keys(), "unknown route unit")
    for question in rows(root,"evaluation_questions.jsonl"):
        check(set(question["required_units"]) <= units.keys(), "unknown evaluation unit")
        check(question["status"] == "authored_not_run_on_llm", "question promoted to model result")
    concepts={c["id"]:c for c in rows(root,"concepts.jsonl")}
    modules=load(root,"modules.json")
    check(modules["runtime_ready"] is False,"module authority overstated")
    module_ids=[m["id"] for m in modules["modules"]]
    check(len(module_ids)==len(set(module_ids)),"duplicate module")
    assigned=[]
    for module in modules["modules"]:
        check(bool(module["body"]) and set(module["concept_ids"])<=concepts.keys(),"bad module contents")
        check(set(module["source_unit_ids"])<=units.keys(),"unknown module source")
        assigned.extend(module["concept_ids"])
        check(all(concepts[c]["module_id"]==module["id"] for c in module["concept_ids"]),"concept module mismatch")
    check(set(assigned)==concepts.keys() and len(assigned)==len(set(assigned)),"concept module coverage differs")
    check({uid for m in modules["modules"] for uid in m["source_unit_ids"]}==units.keys(),"source unit missing domain module")
    concept_visited,concept_active=set(),set()
    def visit_concept(cid):
        check(cid not in concept_active,"concept dependency cycle")
        if cid in concept_visited:return
        concept_active.add(cid)
        for parent in concepts[cid]["requires"]:visit_concept(parent)
        concept_active.remove(cid);concept_visited.add(cid)
    for c in concepts.values():
        check(c["body"] and c["conditions"] and c["misuse"] and c["limits"] and c["source_distinctions"],"concept lost context")
        check(c["basis"]=="researcher_source_synthesis" and c["runtime_ready"] is False,"concept authority overstated")
        check(bool(c["knowledge_ids"]) and set(c["knowledge_ids"])<=units.keys(),"unknown concept source")
        check(set(c["requires"])<=concepts.keys(),"unknown concept prerequisite")
    for cid in concepts:visit_concept(cid)
    coverage = load(root, "coverage.json")
    check(coverage["audio_checked"] is False and coverage["all_frames_watched"] is False and coverage["all_zeussy_knowledge_complete"] is False, "coverage overstated")
    check(coverage["original_media_equivalence_certified"] is False and coverage["model_understanding_evaluated"] is False, "source or model certification overstated")
    check(coverage["subtitle_cues_read"] == total_cues and coverage["evidence_frames_included"] == len(frames), "coverage count differs")
    check(coverage["local_media_duration_ms"] == sum(x["duration_ms"] for x in lessons), "duration count differs")
    counts = {"lessons":len(lessons), "cues":total_cues, "units":len(units), "cases":len(cases), "frames":len(frames), "sections":len(sections), "corrections":len(corrections), "relations":len(relations), "sources":len(sources),"concepts":len(concepts),"modules":len(module_ids)}
    check(counts == manifest["counts"], "counts differ")
    return {"valid":True, "release_id":manifest["release_id"], "runtime_ready":False, "counts":counts}


def read(root: Path, requested: list[str], case_ids: list[str], route_name: str | None, concept_ids: list[str] | None = None, module_id: str | None = None) -> dict:
    validate(root)
    units = {x["id"]:x for x in rows(root,"knowledge.jsonl")}
    cases = {x["id"]:x for x in rows(root,"cases.jsonl")}
    routes = load(root,"reading_routes.json")
    concepts={c["id"]:c for c in rows(root,"concepts.jsonl")}
    selected_concepts=set(concept_ids or [])
    if module_id:
        module=next((m for m in load(root,"modules.json")["modules"] if m["id"]==module_id),None)
        check(module is not None,"unknown module")
        selected_concepts.update(module["concept_ids"])
        requested=requested+module["source_unit_ids"]
    concept_active=set()

    def include_concept(cid: str) -> None:
        check(cid in concepts,"unknown concept")
        check(cid not in concept_active,"concept dependency cycle")
        concept_active.add(cid)
        for parent in concepts[cid]["requires"]:
            if parent not in selected_concepts:
                include_concept(parent)
        concept_active.remove(cid)
        selected_concepts.add(cid)

    for cid in list(selected_concepts):include_concept(cid)
    for cid in sorted(selected_concepts):requested=requested+concepts[cid]["knowledge_ids"]
    selected, active = set(), set()

    def include(uid: str) -> None:
        check(uid in units, "unknown requested unit")
        check(uid not in active, "dependency cycle")
        if uid in selected:
            return
        active.add(uid)
        for parent in units[uid]["requires"]:
            include(parent)
        active.remove(uid); selected.add(uid)

    if route_name:
        route = next((x for x in routes["routes"] if x["id"] == route_name), None)
        check(route is not None, "unknown reading route")
        requested = requested + route["unit_ids"]
    check(bool(requested or case_ids), "choose a unit, case, or reading route")
    for uid in routes["common_unit_ids"] + requested:
        include(uid)
    chosen_cases = []
    for cid in case_ids:
        check(cid in cases, "unknown requested case")
        case = cases[cid]; chosen_cases.append(case)
        for uid in case["knowledge_ids"]:
            include(uid)
    chosen = [units[uid] for uid in sorted(selected)]
    related = [c for c in cases.values() if set(c["knowledge_ids"]) & selected]
    corrections = rows(root,"corrections.jsonl")
    frame_ids = {f for x in chosen + chosen_cases + corrections for f in x["frame_ids"]}
    payload = {"schema_version":"ict_cross_series_research_read_v2", "release_id":load(root,"manifest.json")["release_id"],
               "manifest_sha256":sha(root/"manifest.json"), "requested_unit_ids":requested, "requested_case_ids":case_ids,
               "full_units":chosen, "full_cases":chosen_cases,
               "full_concepts":[concepts[c] for c in sorted(selected_concepts)],"requested_module":module_id,
               "related_case_index":[{"id":c["id"],"title":c["title"],"knowledge_ids":c["knowledge_ids"]} for c in related],
               "all_corrections":corrections, "frames":[f for f in rows(root,"frames.jsonl") if f["id"] in frame_ids],
               "relations":[r for r in rows(root,"relations.jsonl") if r["from"] in selected or r["to"] in selected],
               "application_boundary":routes, "runtime_ready":False,"llm_called":False,"live_market_evidence":[],"execution_intent":None,
               "note":"离线研究读取；完整记录和明确依赖不截断。案例索引不是案例正文；图片索引不是已看图；尚未验证生产最小必读范围。"}
    payload["payload_sha256"] = hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate","map","read"])
    parser.add_argument("--bundle",type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument("--unit",action="append",default=[])
    parser.add_argument("--case",action="append",default=[])
    parser.add_argument("--route")
    parser.add_argument("--concept",action="append",default=[])
    parser.add_argument("--module")
    args = parser.parse_args(); root = args.bundle.resolve()
    try:
        if args.command == "validate": result = validate(root)
        elif args.command == "map":
            validate(root);result={"modules":load(root,"modules.json"),"concept_index":[{"id":c["id"],"title":c["title"],"module_id":c["module_id"]} for c in rows(root,"concepts.jsonl")],"topics":load(root,"topic_index.json"),"reading_routes":load(root,"reading_routes.json")}
        else: result=read(root,args.unit,args.case,args.route,args.concept,args.module)
        print(json.dumps(result,ensure_ascii=True))
    except (CourseError, OSError, ValueError, KeyError) as error:
        print(json.dumps({"valid":False,"error":str(error)},ensure_ascii=True)); raise SystemExit(1)


if __name__ == "__main__": main()
