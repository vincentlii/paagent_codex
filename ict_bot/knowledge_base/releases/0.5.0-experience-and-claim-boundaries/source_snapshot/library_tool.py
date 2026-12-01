"""Read an immutable three-layer ICT research library; no model or market access."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


class LibraryError(ValueError):
    pass


def check(value, message):
    if not value:
        raise LibraryError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def member(root, name):
    path = Path(name)
    check(not path.is_absolute() and '..' not in path.parts, 'unsafe member path')
    result = (root / path).resolve()
    check(result.is_relative_to(root.resolve()), 'member leaves library')
    return result


def load(root, name):
    return json.loads(member(root, name).read_text(encoding='utf-8'))


def rows(root, name):
    data = [json.loads(s) for s in member(root, name).read_text(encoding='utf-8').splitlines()]
    check(len({x['id'] for x in data}) == len(data), 'duplicate ID: '+name)
    return data


def corpus_tool(root):
    path = member(root, 'source_archive/courses/course_tool.py')
    spec = importlib.util.spec_from_file_location('ict_archived_corpus_tool', path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def content(root):
    course = root / 'source_archive/courses'
    units = {x['id']: x for x in rows(course, 'knowledge.jsonl')}
    extra = rows(root, 'source_archive/public_units.jsonl')
    check(not units.keys() & {x['id'] for x in extra}, 'public/course ID collision')
    units.update({x['id']: x for x in extra})
    concepts = {x['id']: x for x in rows(root, 'unified/concepts.jsonl')}
    return course, units, concepts


def closure(ids, records, field='requires'):
    selected, active = set(), set()
    def include(uid):
        check(uid in records, 'unknown dependency: '+uid)
        check(uid not in active, 'dependency cycle: '+uid)
        if uid in selected:
            return
        active.add(uid)
        for other in records[uid].get(field, []):
            include(other)
        active.remove(uid)
        selected.add(uid)
    for uid in ids:
        include(uid)
    return selected


def validate(root):
    m = load(root, 'manifest.json')
    check(m['schema_version']=='ict_three_layer_library_v1', 'wrong schema')
    check(m['runtime_ready'] is False and m['trade_authorization'] is False, 'library authority overstated')
    listed = [x['path'] for x in m['members']]
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    check(len(listed)==len(set(listed)) and actual==set(listed)|{'manifest.json'}, 'manifest membership differs')
    for item in m['members']:
        p = member(root, item['path'])
        check(p.stat().st_size==item['bytes'] and sha(p)==item['sha256'], 'member mismatch: '+item['path'])
    course, units, concepts = content(root)
    corpus_tool(root).validate(course)
    check(sha(course/'manifest.json')==m['course_manifest_sha256'], 'archived course identity differs')
    course_sources={s['id']:s for s in rows(course,'sources.jsonl')}
    lessons={s['id']:s for s in rows(course,'lessons.jsonl')}
    for frame in rows(root,'source_archive/extra_frames.jsonl'):
        check(frame['lesson_id'] in lessons and frame['source_sha256']==course_sources[frame['lesson_id']+'-VIDEO-LOCAL']['sha256'], 'extra frame source identity differs')
        check(sha(member(root,frame['path']))==frame['sha256'], 'extra frame bytes differ')
        check(0<=frame['video_time_ms']<lessons[frame['lesson_id']]['duration_ms'], 'extra frame PTS outside source')
        check(frame['audio_checked'] is False and frame['visual_reviewed'] is True, 'extra frame review overstated')
    asr=load(root,'source_archive/review_evidence/english_asr/source_receipt.json')
    check(asr['audio_checked'] is False and asr['asr_accuracy_certified'] is False and asr['same_timeline_as_local_carrier'] is False, 'ASR certification overstated')
    check(sha(member(root,'source_archive/review_evidence/'+asr['source_path']))==asr['sha256'], 'ASR original differs')
    check(len(rows(root,'source_archive/review_evidence/'+asr['index_path']))==asr['cue_count'], 'ASR cue coverage differs')
    public = {x['id']: x for x in rows(root, 'source_archive/public_sources.jsonl')}
    extra = rows(root, 'source_archive/public_units.jsonl')
    for u in extra:
        check(all(u.get(f) for f in ['body','conditions','misuse','limits','source_ids','source_locators']), 'public unit context missing')
        check(u['runtime_ready'] is False and u['complete_trade_rule'] is False, 'public unit promoted')
        check(set(u['source_ids'])<=public.keys(), 'unknown public source')
        check(all(public[s]['body_read'] is True for s in u['source_ids']), 'unread source used as teaching')
        check(set(u['concept_ids'])<=concepts.keys(), 'unknown unit concept')
        for locator in u['source_locators']:
            check(locator['source_id'] in u['source_ids'] and locator.get('url','').startswith('https://'), 'public locator differs')
    closure(units, units)
    for c in concepts.values():
        check(all(c.get(f) for f in ['body','conditions','misuse','limits','source_distinctions','knowledge_ids']), 'concept context missing')
        check(c['basis']=='researcher_source_synthesis' and c['runtime_ready'] is False, 'concept authority overstated')
        check(set(c['knowledge_ids'])<=units.keys(), 'unknown concept support')
    closure(concepts, concepts)
    modules = load(root, 'unified/modules.json')['modules']
    assigned = [cid for mod in modules for cid in mod['concept_ids']]
    check(set(assigned)==concepts.keys() and len(assigned)==len(set(assigned)), 'module concept coverage differs')
    check(all(concepts[c]['module_id']==mod['id'] for mod in modules for c in mod['concept_ids']), 'concept module differs')
    check(all(set(mod['source_unit_ids'])<=units.keys() for mod in modules), 'unknown domain source unit')
    check({uid for mod in modules for uid in mod['source_unit_ids']}==units.keys(), 'domain source coverage differs')
    decisions = rows(root, 'unified/ambiguity_audit.jsonl')
    original = {x['id']: x for x in rows(course,'corrections.jsonl')}
    old_decisions = {x['id']:x for x in decisions if x.get('origin_correction_id')}
    check(set(old_decisions)==original.keys(), 'old ambiguity audit coverage differs')
    allowed = set(load(root,'unified/audit_statuses.json'))
    for d in decisions:
        check(d['status'] in allowed and d['decision'] and d['application_restriction'], 'invalid ambiguity decision')
        check(d['audio_checked'] is False, 'audit audio certification overstated')
        for name in d['evidence_files']:
            check(member(root,name).is_file(), 'missing audit evidence')
        if d.get('origin_correction_id'):
            check(d['origin_correction_id']==d['id'], 'ambiguity identity differs')
            digest=hashlib.sha256(json.dumps(original[d['id']],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            check(digest==d['original_record_sha256'], 'original correction digest differs')
    app = load(root, 'application/knowledge_manifest.json')
    check(app['runtime_ready'] is False and app['trade_authorization'] is False and app['model_evaluated'] is False, 'application authority overstated')
    check(not app['numeric_defaults'] and not app['runtime_actions_enabled'], 'application invents execution defaults')
    check(len({p['id'] for p in app['profiles']})==len(app['profiles']), 'duplicate profile')
    check(set(app['excluded_concept_ids'])<=concepts.keys(), 'unknown excluded concept')
    for profile in app['profiles']:
        selected = closure(app['always_concept_ids']+profile['concept_ids'], concepts)
        check(not selected & set(app['excluded_concept_ids']), 'research branch entered default profile')
        support=closure([u for cid in selected for u in concepts[cid]['knowledge_ids']],units)
        check(not any(units[uid].get('research_branch') for uid in support), 'research branch unit entered default profile')
    check(all(concepts[c].get('research_branch') for c in app['excluded_concept_ids']), 'excluded branch identity missing')
    check(all(x['runtime_ready'] is False for x in [load(root,'application/data_requirements.json'),load(root,'application/compilation_boundary.json')]), 'application contract promoted')
    audit_by_id={d['id']:d for d in decisions}
    revised=set()
    for update in rows(root,'unified/reading_updates.jsonl'):
        check(update['unit_id'] in units and update['unit_id'] not in revised, 'invalid reading update identity')
        revised.add(update['unit_id'])
        check(update['body'] and update['limits'] and update['runtime_ready'] is False, 'reading update context missing')
        check(update['basis'] in ['visible_original_language_text','user_english_asr_semantic_comparison'] and bool(update['audit_ids']) and set(update['audit_ids'])<=audit_by_id.keys(), 'reading update lacks evidence')
        if update['basis']=='user_english_asr_semantic_comparison':check(update.get('source_evidence_id')==asr['id'], 'reading update ASR identity differs')
        check(all(audit_by_id[x]['evidence_files'] for x in update['audit_ids']), 'reading update evidence missing')
        digest=hashlib.sha256(json.dumps(units[update['unit_id']],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        check(digest==update['original_unit_sha256'], 'reading update original differs')
        check(all(update['original_'+key]==units[update['unit_id']][key] for key in ['conditions','misuse','limits']), 'reading update loses source context')
    coverage = load(root, 'coverage.json')
    check(coverage['all_internet_sources_complete'] is False and coverage['original_audio_certified'] is False and coverage['model_evaluated'] is False, 'coverage overstated')
    catalog=rows(root,'source_archive/video_collection_queue.jsonl')
    check(len(catalog)==coverage['metadata_video_inventory_count'] and sum(bool(v['local_lesson_ids']) for v in catalog)==coverage['local_course_video_candidates'], 'video queue coverage differs')
    check(all(v['official_body_certified'] is False and set(v['local_lesson_ids'])<=lessons.keys() for v in catalog), 'video metadata promoted to original body')
    counts = dict(course_units=len(units)-len(extra),public_units=len(extra),concepts=len(concepts),modules=len(modules),public_sources=len(public),ambiguity_decisions=len(decisions))
    check(counts==m['counts'], 'counts differ')
    return {'valid':True,'release_id':m['release_id'],'counts':counts,'runtime_ready':False}


def read(root, profile_id=None, concept_ids=None, unit_ids=None, case_ids=None):
    validate(root)
    course, units, concepts = content(root)
    app = load(root,'application/knowledge_manifest.json')
    requested = list(concept_ids or [])+app['always_concept_ids']
    if profile_id:
        profile = next((p for p in app['profiles'] if p['id']==profile_id),None)
        check(profile is not None,'unknown profile')
        requested += profile['concept_ids']
    check(profile_id or concept_ids or unit_ids or case_ids, 'choose profile/concept/unit/case')
    selected_concepts=closure(requested,concepts)
    requested_units=list(unit_ids or [])+[uid for cid in selected_concepts for uid in concepts[cid]['knowledge_ids']]
    cases = {c['id']:c for c in rows(course,'cases.jsonl')}
    chosen_cases=[]
    for cid in case_ids or []:
        check(cid in cases,'unknown case')
        chosen_cases.append(cases[cid]);requested_units+=cases[cid]['knowledge_ids']
    selected_units=closure(requested_units,units)
    selected=[units[uid] for uid in sorted(selected_units)]
    selected_lessons={u['lesson_id'] for u in selected if 'lesson_id' in u}
    related_corrections=[]
    for c in rows(course,'corrections.jsonl'):
        same=[u for u in selected if u.get('lesson_id')==c['lesson_id']]
        if c.get('cue_locator_kind')=='explicit_cue_indices':
            overlap=any(any(u['cue_range'][0]<=q<=u['cue_range'][1] for q in c['cues']) for u in same)
        else:
            overlap=any(min(c['cues'])<=u['cue_range'][1] and max(c['cues'])>=u['cue_range'][0] for u in same)
        if overlap:related_corrections.append(c)
    correction_ids={c['id'] for c in related_corrections}
    updates=[u for u in rows(root,'unified/reading_updates.jsonl') if u['unit_id'] in selected_units]
    correction_ids.update(a for u in updates for a in u['audit_ids'])
    audits=[d for d in rows(root,'unified/ambiguity_audit.jsonl') if d['id'] in correction_ids or set(d.get('unit_ids',[])) & selected_units]
    frame_ids={fid for u in selected+chosen_cases+related_corrections for fid in u.get('frame_ids',[])}
    frames=[dict(f,library_path='source_archive/courses/'+f['path']) for f in rows(course,'frames.jsonl') if f['id'] in frame_ids]
    public_sources={s['id']:s for s in rows(root,'source_archive/public_sources.jsonl')}
    public_ids={sid for u in selected for sid in u.get('source_ids',[])}
    exclusions=set(app['excluded_concept_ids']) & selected_concepts
    result={'schema_version':'ict_three_layer_read_v1','release_id':load(root,'manifest.json')['release_id'],'manifest_sha256':sha(root/'manifest.json'),
            'requested_profile':profile_id,'full_concepts':[concepts[cid] for cid in sorted(selected_concepts)],'full_units':selected,'full_cases':chosen_cases,
            'public_source_records':[public_sources[s] for s in sorted(public_ids)],
            'supplementary_transcripts':[load(root,'source_archive/review_evidence/english_asr/source_receipt.json')] if 'AF01' in selected_lessons else [],
            'related_case_index':[{'id':c['id'],'title':c['title'],'knowledge_ids':c['knowledge_ids']} for c in cases.values() if set(c['knowledge_ids']) & selected_units],
            'original_corrections':related_corrections,'ambiguity_decisions':audits,'reading_updates':updates,'frames':frames,
            'extra_evidence_files':sorted({p for d in audits for p in d['evidence_files']}),
            'application_manifest':app,'data_requirements':load(root,'application/data_requirements.json'),'compilation_boundary':load(root,'application/compilation_boundary.json'),
            'explicit_research_branches':sorted(exclusions),'research_branch_unit_ids':[u['id'] for u in selected if u.get('research_branch')],
            'runtime_ready':False,'trade_authorization':False,'llm_called':False,'live_market_evidence':[], 'execution_intent':None,
            'note':'完整概念/原源主张/前提不截断；reading_updates是针对原记录指定文字的有证据新阅读稿，按audit_ids并读，原记录不能覆盖已确认修订。相关纠错按课程cue窗口关联。案例/图片索引不等于正文/视觉已读；无模型质量或生产最小必读集认证。'}
    result['payload_sha256']=hashlib.sha256(json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['validate','map','read']);p.add_argument('--bundle',type=Path,default=Path(__file__).resolve().parent)
    p.add_argument('--profile');p.add_argument('--concept',action='append',default=[]);p.add_argument('--unit',action='append',default=[]);p.add_argument('--case',action='append',default=[])
    args=p.parse_args();root=args.bundle.resolve()
    try:
        if args.command=='validate':result=validate(root)
        elif args.command=='map':
            validate(root);result={'modules':load(root,'unified/modules.json'),'profiles':load(root,'application/knowledge_manifest.json'),'coverage':load(root,'coverage.json')}
        else:result=read(root,args.profile,args.concept,args.unit,args.case)
        print(json.dumps(result,ensure_ascii=True))
    except (LibraryError,ValueError,KeyError,OSError) as error:
        print(json.dumps({'valid':False,'error':str(error)},ensure_ascii=True));raise SystemExit(1)


if __name__=='__main__':main()
