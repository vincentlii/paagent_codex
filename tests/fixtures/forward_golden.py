"""Fixed fake-provider records for behavior-preserving orchestration changes.

Only external clock/UUID and source-code identity declarations are pinned.
Actual validators, knowledge, routing, prices, references and record fields run
unchanged and are compared in full; no semantic field is filtered afterward.
"""
import copy
import json
from contextlib import ExitStack,contextmanager
from datetime import datetime,timezone
from unittest.mock import MagicMock,patch
from uuid import UUID

NOW=1_800_000_000_000
SCENARIOS=('original_pa','vpa_off','shadow','joint','gate_stop','vpa_failure')


class FixedDatetime(datetime):
    @classmethod
    def now(cls,tz=None):
        value=datetime.fromtimestamp(NOW/1000,timezone.utc)
        return value.astimezone(tz) if tz is not None else value.replace(tzinfo=None)

    @classmethod
    def fromtimestamp(cls,timestamp,tz=None):
        value=datetime.fromtimestamp(timestamp,timezone.utc)
        return value.astimezone(tz) if tz is not None else value.replace(tzinfo=None)


@contextmanager
def frozen_external_identity():
    with ExitStack() as stack:
        for name,value in (('time.time',lambda:NOW/1000),('time.monotonic',lambda:1000.),
                ('time.perf_counter',lambda:1000.),
                ('pa_agent.orchestrator.pipeline_support.now_local_ms',lambda:NOW),
                ('pa_agent.orchestrator.pipeline_support.datetime',FixedDatetime),
                ('pa_agent.orchestrator.persistence.datetime',FixedDatetime),
                ('pa_agent.records.schema.uuid4',lambda:UUID('11111111-1111-4111-8111-111111111111')),
                ('pa_agent.quality.runtime_fingerprint.analysis_runtime_fingerprint',lambda *a,**k:'a'*64),
                ('pa_agent.quality.runtime_fingerprint.loaded_validation_fingerprint',lambda:'b'*64)):
            stack.enter_context(patch(name,value))
        # Freeze the documented offline estimator; no tokenizer download or
        # local cache state may alter the golden record's descriptive metrics.
        stack.enter_context(patch('pa_agent.ai.token_counter._encoding',lambda hint:None))
        yield


def run_scenario(name):
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.ai.router import route_strategy_files
    from pa_agent.config.paths import PROMPT_DIR
    from pa_agent.config.settings import Settings,PromptSettings,ValidationSettings
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator
    from pa_agent.records.codec import dump_record
    from pa_agent.util.threading import CancelToken
    from tests.integration.conftest import VALID_STAGE1,VALID_STAGE2,make_frame,make_reply
    from tests.unit.test_joint_pipeline_runtime import run_joint
    from tests.unit.test_pa_vpa_joint_orchestrator import _orchestrator,_vpa_report
    assert name in SCENARIOS
    with frozen_external_identity():
        if name in {'joint','vpa_failure','gate_stop'}:
            kwargs={}
            if name=='gate_stop':
                stage1=copy.deepcopy(VALID_STAGE1)
                stage1.update(cycle_position='unknown',gate_result='wait',gate_trace=[dict(node_id='1.2',
                    question='是否能识别市场周期？',answer='否',action='等待',reason='多个合理周期假设。',bar_range='K5-K1')])
                kwargs['stage1_override']=stage1
            record,calls,writer=run_joint(vpa_failure=name=='vpa_failure',**kwargs)
        elif name=='shadow':
            orchestrator,client,writer=_orchestrator('shadow',vpa_replies=[make_reply(_vpa_report())],joint_replies=[])
            orchestrator._validator=JsonValidator(ValidationSettings(retry_enabled=False))
            record=orchestrator.submit(make_frame(),CancelToken(),lambda event:None)
            calls=[c['stage'] for c in record.call_attempts]
        else:
            settings=(Settings(prompt=PromptSettings(vpa_mode='off'),validation=ValidationSettings(retry_enabled=False))
                if name=='vpa_off' else None)
            client=MagicMock()
            client.stream_chat.side_effect=[make_reply(copy.deepcopy(VALID_STAGE1)),make_reply(copy.deepcopy(VALID_STAGE2))]
            writer=MagicMock()
            for operation in (writer.save_full,writer.save_partial):
                operation.return_value.ok=True
                operation.return_value.audit_ok=True
            reader=MagicMock()
            reader.read_for_stage2.return_value=[]
            orchestrator=TwoStageOrchestrator(client=client,assembler=PromptAssembler(PROMPT_DIR),
                router=route_strategy_files,validator=JsonValidator(),pending_writer=writer,exp_reader=reader,settings=settings)
            record=orchestrator.submit(make_frame(),CancelToken(),lambda event:None)
            calls=[c['stage'] for c in record.call_attempts]
        return dict(record=dump_record(record),calls=calls,
            full_writes=writer.save_full.call_count,partial_writes=writer.save_partial.call_count)


def canonical_bytes(value):
    return (json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode('utf-8')
