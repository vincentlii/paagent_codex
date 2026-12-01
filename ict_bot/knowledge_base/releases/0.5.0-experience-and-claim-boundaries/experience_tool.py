"""Offline effective knowledge and source-backed teaching experience delivery."""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


class ExperienceError(ValueError):pass


def check(value,message):
    if not value:raise ExperienceError(message)


def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def load(root,name):return json.loads((root/name).read_text(encoding='utf-8'))
def rows(root,name):
    data=[json.loads(s) for s in (root/name).read_text(encoding='utf-8').splitlines()]
    check(len({x['id'] for x in data})==len(data),'duplicate ID: '+name);return data


def parent(root):
    snapshot=root if load(root,'manifest.json')['schema_version']=='ict_three_layer_library_v1' else root/'source_snapshot'
    spec=importlib.util.spec_from_file_location('ict_parent_delivery',snapshot/'library_tool.py')
    tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
    return snapshot,tool


def effective(packet):
    revised={u['unit_id']:u for u in packet['reading_updates']}
    units=[]
    for source in packet['full_units']:
        unit=dict(source);update=revised.get(source['id'])
        unit['source_record_sha256']=digest(source)
        unit['source_limits']=source['limits']
        unit['reading_update_ids']=[]
        if update:
            check(update['original_unit_sha256']==digest(source),'effective update source differs')
            for key in ['title','body','limits']:
                if key in update:unit[key]=update[key]
            unit['reading_update_ids']=[update['id']]
            unit['reading_basis']=update['basis']
            unit['replacement_scope']=update['replacement_scope']
        unit['effective_content_sha256']=digest(unit)
        units.append(unit)
    return units


def validate(root):
    m=load(root,'manifest.json');snapshot,tool=parent(root)
    if snapshot==root:return tool.validate(root)
    check(m['schema_version']=='ict_teaching_experience_library_v1','wrong experience schema')
    check(m['runtime_ready'] is False and m['trade_authorization'] is False,'experience authority overstated')
    listed=[x['path'] for x in m['members']]
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    check(len(listed)==len(set(listed)) and set(listed)|{'manifest.json'}==actual,'manifest membership differs')
    for item in m['members']:
        name=Path(item['path']);check(not name.is_absolute() and '..' not in name.parts,'unsafe member path')
        p=(root/name).resolve();check(p.is_relative_to(root.resolve()),'member leaves bundle')
        check(p.stat().st_size==item['bytes'] and sha(p)==item['sha256'],'member mismatch: '+item['path'])
    tool.validate(snapshot)
    check(sha(snapshot/'manifest.json')==m['parent_manifest_sha256'],'parent identity differs')
    course,units,concepts=tool.content(snapshot)
    cases={x['id']:x for x in tool.rows(course,'cases.jsonl')};frames={f['id']:f for f in tool.rows(course,'frames.jsonl')}
    audits={x['id']:x for x in tool.rows(snapshot,'unified/ambiguity_audit.jsonl')}
    unresolved={i for i,a in audits.items() if a['status'] in ['open_needs_original_audio','partially_resolved','open_source_conflict']}
    actions=rows(root,'ambiguity/claim_boundaries.jsonl')
    check({a['id'] for a in actions}==unresolved,'unresolved claim coverage differs')
    for a in actions:
        check(a['status']==audits[a['id']]['status'],'ambiguity status silently changed')
        check(all(a.get(k) for k in ['known_claims','unknown_claims','affected_unit_ids','affected_decision_fields','usable_scope','excluded_inferences','evidence_needed','further_review']),'claim boundary context missing')
        check(set(a['affected_unit_ids'])<=units.keys(),'unknown affected source')
        check(a['priority'] in ['critical','high','lexical'],'unknown ambiguity priority')
        check(a['audio_checked'] is False and a['source_status_changed'] is False,'claim evidence authority overstated')
        check(a['parent_audit_sha256']==digest(audits[a['id']]),'claim parent audit identity differs')
        for ref in a['evidence_refs']:
            if ref.get('path') and not str(ref['path']).startswith('https://'):
                path=Path(ref['path']);check(not path.is_absolute() and '..' not in path.parts,'unsafe claim evidence path')
                check((snapshot/path).is_file(),'missing claim evidence')
    cards=rows(root,'experience/cards.jsonl')
    for c in cards:
        check(c['basis']=='researcher_source_synthesis' and c['runtime_ready'] is False and c['empirical_trade_evidence'] is False and c['causal_reconstruction_verified'] is False,'teaching experience promoted')
        check(all(c.get(k) for k in ['concept_ids','unit_ids','case_ids','frame_ids','context','relations','decision_sequence','conditions','invalidation','alternative','misuse','limits','transferable_principle','unknowns']),'experience context missing')
        check(set(c['concept_ids'])<=concepts.keys() and set(c['unit_ids'])<=units.keys(),'unknown experience knowledge')
        check(set(c['case_ids'])<=cases.keys() and set(c['frame_ids'])<=frames.keys(),'unknown experience evidence')
        check(set(c['frame_ids'])<={f for cid in c['case_ids'] for f in cases[cid]['frame_ids']},'experience image outside source cases')
        check(c['counterexample']['basis']=='authored_counterfactual' and c['counterexample']['changed_condition'] and c['counterexample']['reasoning_effect'],'counterexample provenance missing')
        check(set(c.get('audit_ids',[]))<=audits.keys(),'unknown experience audit')
    coverage=rows(root,'experience/case_coverage.jsonl')
    check({c['id'] for c in coverage}==cases.keys(),'case coverage differs')
    by_card={c['id']:c for c in cards}
    for c in coverage:
        expected={x['id'] for x in cards if c['id'] in x['case_ids']}
        check(set(c['experience_ids'])==expected,'case card coverage differs')
        check(c['status']==('distilled_teaching_example' if expected else 'source_archive_not_distilled'),'case processing scope overstated')
        check(c['empirical_trade_evidence'] is False,'case evidence promoted')
    app=load(root,'application/experience_profiles.json')
    check(app['runtime_ready'] is False and app['trade_authorization'] is False,'profile authority overstated')
    parent_profiles={p['id'] for p in tool.load(snapshot,'application/knowledge_manifest.json')['profiles']}
    check(set(app['profiles'])==parent_profiles,'profile coverage differs')
    check(all(set(ids)<=by_card.keys() for ids in app['profiles'].values()),'unknown profile experience')
    check(bool(app['ambiguity_usage_policy']),'ambiguity usage policy missing')
    scenarios=rows(root,'evaluation/public_scenarios.jsonl')
    safe_fields={'id','basis','facts','question','response_requirements','experience_ids'}
    for s in scenarios:
        check(set(s)==safe_fields and s['basis']=='authored_teaching_scenario_not_historical_replay','unsafe scenario fields')
        check(s['facts'] and s['question'] and s['response_requirements'],'scenario empty')
        check(set(s['experience_ids'])<=by_card.keys(),'unknown scenario experience')
    counts=dict(experiences=len(cards),source_cases=len(cases),distilled_source_cases=sum(bool(c['experience_ids']) for c in coverage),claim_boundaries=len(actions),public_scenarios=len(scenarios))
    check(counts==m['counts'],'counts differ')
    return {'valid':True,'release_id':m['release_id'],'counts':counts,'runtime_ready':False}


def read(root,profile_id=None,concept_ids=None,unit_ids=None,case_ids=None,experience_ids=None):
    validate(root);snapshot,tool=parent(root)
    cards=[]
    if snapshot!=root:
        index={c['id']:c for c in rows(root,'experience/cards.jsonl')}
        requested=list(experience_ids or [])
        if profile_id:requested+=load(root,'application/experience_profiles.json')['profiles'].get(profile_id,[])
        check(set(requested)<=index.keys(),'unknown experience')
        cards=[index[i] for i in dict.fromkeys(requested)]
    else:check(not experience_ids,'experience requires new bundle')
    packet=tool.read(snapshot,profile_id,list(concept_ids or [])+[i for c in cards for i in c['concept_ids']],list(unit_ids or [])+[i for c in cards for i in c['unit_ids']],case_ids)
    packet.pop('payload_sha256',None)
    packet['schema_version']='ict_effective_teaching_read_v1'
    packet['source_library_release_id']=packet['release_id']
    packet['release_id']=load(root,'manifest.json')['release_id']
    packet['source_library_manifest_sha256']=packet['manifest_sha256']
    packet['manifest_sha256']=sha(root/'manifest.json')
    prefix='' if snapshot==root else 'source_snapshot/'
    packet['source_record_path_base']=prefix or '.'
    packet['frames']=[dict(f,library_path=prefix+f['library_path']) for f in packet['frames']]
    packet['extra_evidence_files']=[prefix+p for p in packet['extra_evidence_files']]
    packet['audit_evidence_index']=[{'audit_id':d['id'],'library_paths':[prefix+p for p in d['evidence_files']]} for d in packet['ambiguity_decisions']]
    packet['supplementary_transcript_paths']=[{'id':s['id'],'library_source_path':prefix+'source_archive/review_evidence/'+s['source_path'],
        'library_index_path':prefix+'source_archive/review_evidence/'+s['index_path']} for s in packet['supplementary_transcripts']]
    packet['effective_units']=effective(packet)
    packet['full_experiences']=cards
    selected={u['id'] for u in packet['effective_units']}
    packet['claim_boundaries']=[a for a in rows(root,'ambiguity/claim_boundaries.jsonl') if set(a['affected_unit_ids']) & selected] if snapshot!=root else []
    packet['ambiguity_usage_policy']=load(root,'application/experience_profiles.json')['ambiguity_usage_policy'] if snapshot!=root else []
    packet['model_reading_order']=['full_concepts','effective_units','claim_boundaries','full_experiences','full_cases_when_explicitly_requested']
    packet['original_records_policy']='full_units/source_limits为完整原始审计记录；effective_units为当前阅读语义。不能让原已纠正词或过期限制覆盖当前修订。'
    packet['image_policy']='经验先以关系/条件递送；原教学图仅在需要视觉回查时提供，索引不证明已看图。'
    packet['note']='离线教材读取，不是当前行情判断。经验、构造反例与真实执行结果严格分层。'
    packet['payload_sha256']=digest(packet)
    return packet


def scenario(root,sid):
    validate(root);item=next((s for s in rows(root,'evaluation/public_scenarios.jsonl') if s['id']==sid),None)
    check(item is not None,'unknown scenario')
    result={k:item[k] for k in ['id','basis','facts','question','response_requirements']}
    result.update(schema_version='ict_blind_teaching_question_v1',historical_replay=False,market_evidence=False,answer_included=False,source_images_included=False)
    result['payload_sha256']=digest(result)
    return result


def model_read(root,**kwargs):
    """Keep complete effective semantics; original drafts remain in the audit view."""
    result=read(root,**kwargs)
    result.pop('payload_sha256',None)
    originals=result.pop('full_units')
    result['original_unit_index']=[{'id':u['id'],'source_record_sha256':digest(u)} for u in originals]
    updates=result.pop('reading_updates')
    result['reading_update_provenance']=[{k:u[k] for k in ['id','unit_id','audit_ids','basis','original_unit_sha256','replacement_scope']} for u in updates]
    result['schema_version']='ict_effective_model_read_v1'
    result['reading_view']='complete_current_knowledge_original_drafts_on_demand'
    result['original_records_policy']='当前完整语义在effective_units，原source_limits继续保留；完整原稿与修订稿可用read审计视图回查，索引hash绑定同一来源。'
    result['payload_sha256']=digest(result)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['validate','map','read','model-read','scenario']);p.add_argument('--bundle',type=Path,default=Path(__file__).resolve().parent)
    p.add_argument('--profile');p.add_argument('--concept',action='append',default=[]);p.add_argument('--unit',action='append',default=[]);p.add_argument('--case',action='append',default=[]);p.add_argument('--experience',action='append',default=[]);p.add_argument('--scenario')
    a=p.parse_args();root=a.bundle.resolve()
    try:
        if a.command=='validate':result=validate(root)
        elif a.command=='scenario':result=scenario(root,a.scenario)
        elif a.command=='map':
            validate(root);result={'experience_index':[{'id':c['id'],'title':c['title'],'concept_ids':c['concept_ids']} for c in rows(root,'experience/cards.jsonl')],'profiles':load(root,'application/experience_profiles.json')}
        else:
            kwargs=dict(profile_id=a.profile,concept_ids=a.concept,unit_ids=a.unit,case_ids=a.case,experience_ids=a.experience)
            result=model_read(root,**kwargs) if a.command=='model-read' else read(root,**kwargs)
        print(json.dumps(result,ensure_ascii=True))
    except (ValueError,KeyError,OSError) as error:
        print(json.dumps({'valid':False,'error':str(error)},ensure_ascii=True));raise SystemExit(1)


if __name__=='__main__':main()
