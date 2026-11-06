"""Explicit reviewable capture, never auto-update expectations in tests."""
import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.fixtures.forward_golden import SCENARIOS,canonical_bytes,run_scenario


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true',help='explicitly capture current full records for review')
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]/'tests'/'fixtures'/'forward_golden_v1'
    manifest={}
    for scenario in SCENARIOS:
        data=canonical_bytes(run_scenario(scenario))
        path=root/f'{scenario}.json.gz'
        if args.write:
            root.mkdir(parents=True,exist_ok=True)
            path.write_bytes(gzip.compress(data,mtime=0))
        else:
            assert gzip.decompress(path.read_bytes())==data,scenario
        manifest[scenario]=dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    print(json.dumps(manifest,indent=2))


if __name__=='__main__':
    main()
