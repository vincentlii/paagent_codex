import gzip
import json
from pathlib import Path

import pytest

from tests.fixtures.forward_golden import SCENARIOS,canonical_bytes,run_scenario

FIXTURES=Path(__file__).resolve().parents[1]/'fixtures'/'forward_golden_v1'


@pytest.mark.parametrize('scenario',SCENARIOS)
def test_full_record_bytes_match_fixed_fake_provider_baseline(scenario):
    path=FIXTURES/f'{scenario}.json.gz'
    assert path.is_file(),f'missing maintained golden record: {scenario}'
    actual=run_scenario(scenario)
    expected=gzip.decompress(path.read_bytes())
    assert canonical_bytes(actual)==expected
    parsed=json.loads(expected)
    if scenario=='vpa_failure':
        assert parsed['partial_writes']==1 and parsed['record']['exception'] is not None
    else:
        assert parsed['full_writes']==1 and parsed['record'].get('exception') is None
    if scenario=='gate_stop':
        assert parsed['calls']==['stage1']
        assert parsed['record']['stage2_decision']['decision']['order_type']=='不下单'
    if scenario in {'original_pa','vpa_off'}:
        assert parsed['calls']==['stage1','stage2']
        assert parsed['record'].get('vpa_evidence') is None
    if scenario=='joint':
        assert parsed['calls']==['stage1','vpa_evidence','stage2']
