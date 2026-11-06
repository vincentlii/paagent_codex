from dataclasses import replace

from pa_agent.ai.higher_timeframe import (
    render_higher_timeframe_context, serialize_agent_higher_timeframe_evidence,
    validate_higher_timeframe_output,
)
from pa_agent.config.settings import Settings
from pa_agent.monitoring.task_factory import create_frozen_analysis_task
from pa_agent.monitoring.frozen_task_codec import encode_task, decode_task
from tests.integration.conftest import make_frame


def contexts():
    frame = make_frame()
    primary = {"status": "available", "frame": replace(frame, timeframe="4h"),
               "timeframe": "4h", "current_timeframe": "1h", "metadata": {}}
    daily = {**primary, "frame": replace(frame, timeframe="1d"), "timeframe": "1d"}
    return frame, {**primary, "protocol_version": "multi_htf_v1", "additional": [daily]}


def test_daily_evidence_is_delivered_with_distinct_validated_ids():
    frame, context = contexts()
    evidence = serialize_agent_higher_timeframe_evidence(context)
    ids = [x["evidence_id"] for x in evidence["evidence"]]
    assert "HTF.H1" in ids and "HTF.H1001" in ids
    assert len(set(ids)) == len(ids)
    assert "HTF.H1001" in render_higher_timeframe_context(context)
    assert not validate_higher_timeframe_output({"htf_context": "HTF.H1001"}, context,
                                               current_frame=frame)
    assert validate_higher_timeframe_output({"htf_context": "HTF.H9999"}, context,
                                           current_frame=frame)


def test_daily_frames_are_frozen_and_change_the_snapshot_identity():
    frame, context = contexts()
    task = create_frozen_analysis_task(frame, context, Settings(), source="binance_usdm",
                                       analysis_fingerprint="a" * 64)
    restored = decode_task(*encode_task(task))
    assert restored.payload.htf_context["additional"][0]["frame"] == context["additional"][0]["frame"]
    daily = context["additional"][0]["frame"]
    changed = {**context, "additional": [{**context["additional"][0], "frame": replace(
        daily, bars=(replace(daily.bars[0], high=daily.bars[0].high + 1), *daily.bars[1:]))}]}
    other = create_frozen_analysis_task(frame, changed, Settings(), source="binance_usdm",
                                        analysis_fingerprint="a" * 64)
    assert task.snapshot_hash != other.snapshot_hash


def test_all_new_htf_bars_reach_frozen_mcp_packet_and_keep_canonical_digest(tmp_path):
    from pathlib import Path
    import json
    from pa_agent.agent_runtime.frozen_job import FrozenAgentJobStore
    from pa_agent.agent_runtime.publisher import CodexJobPublisher
    from pa_agent.agent_runtime.evidence import FrozenEvidenceGateway
    from pa_agent.agent_runtime.evidence_mcp import EvidenceMcpServer
    from pa_agent.agent_runtime.decision_packet import verify_stage1_decision_packet
    from tests.unit.test_codex_job_publisher import _request
    from pa_agent.ai.prompt_assembler import stage1_prompt_txt_files
    from pa_agent.data.base import IndicatorBundle
    frame, context = contexts()
    raw_daily = context['additional'][0]['frame']
    daily = replace(raw_daily, bars=tuple(replace(raw_daily.bars[0], seq=i+1,
        ts_open=raw_daily.bars[0].ts_open-i*86400000) for i in range(60)),
        indicators=IndicatorBundle((100.,)*60, (2.,)*60))
    context['additional'][0]['frame'] = daily
    evidence = serialize_agent_higher_timeframe_evidence(context)
    assert 'HTF.H1060' in {x['evidence_id'] for x in evidence['evidence']}
    assert 'HTF.H1060' in render_higher_timeframe_context(context)
    publisher = CodexJobPublisher(frame=frame, prompt_dir=Path(__file__).resolve().parents[2]/'prompt_engineering',
                                  job_root=tmp_path/'jobs')
    path = publisher(_request('stage1', dict(task_id='multiple-htf', higher_timeframe=evidence,
                                           allowed_knowledge_ids=stage1_prompt_txt_files())), 1)
    job = FrozenAgentJobStore(path.parent).open(path.name)
    server = EvidenceMcpServer(FrozenEvidenceGateway(job), job_digest=job.manifest.job_digest)
    reply = server._call_tool('get_stage1_decision_packet', {})
    assert not reply['isError']
    packet = reply['structuredContent']['decision_packet']
    assert 'HTF.H1060' in {x['evidence_id'] for x in packet['higher_timeframe']['evidence']}
    verify_stage1_decision_packet(packet)
    wire = json.loads(reply['content'][0]['text'])['decision_packet']
    assert list(wire).index('knowledge') < list(wire).index('identity')
