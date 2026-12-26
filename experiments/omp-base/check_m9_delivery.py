"""Rebuild, reproduce a native repair, then read all three copies through an isolated DSH installation."""
import argparse
import asyncio
from hashlib import sha256
import json
from math import dist
import os
from pathlib import Path
import runpy
import subprocess
import sys

from check_m9_roundtrip import (ROOT, PCB, SOURCE, PINNED, PAIRS, check_delta, compare_native,
                                extract, run, save, snapshot)
from tools.boardkit.m9_paths import PathPair, path_evidence, summarize_paths


def verify_location(info, removed):
    """The service sees only the damaged board. Compare against the CLI log afterwards."""
    assert info['status'] == 'unique' and info['sameLayerPairs'] == 28
    assert abs(info['separationMil'] - dist(removed['start'], removed['end'])) < 1e-8
    for key, side, ids in [('start', 'startSide', ['ie274', 'ie281']), ('end', 'endSide', ['ie270'])]:
        point = info[side]
        assert point['layer'] == removed['layer'] and point['traceIds'] == ids
        assert dist(point['pointMil'], removed[key]) < 1e-8
        assert abs(point['maxWidthMil'] - removed['width']) < 1e-8


def audit(root):
    """Cross-check a trusted local run without running CLI, DSH or archived code."""
    def read(name):
        return json.loads((root / name).read_bytes())

    result, delivered = read('report.json'), read('delivery.json')
    assert delivered['passed'] is True and result['passed'] is True
    assert result['sourceUnchanged'] is True and result['staleRejected'] is True
    assert result['source'][PCB] == PINNED and result['source'] == snapshot(SOURCE)
    assert result['zip'] == delivered['zip'] == sha256((root / 'rebuilt.zip').read_bytes()).hexdigest()
    sessions = result['sessions']
    assert [s['phase'] for s in sessions] == [
        'baseline', 'before', 'inject', 'fault', 'checkpoint', 'write', 'reopen']
    assert len({s['sessionId'] for s in sessions if s['closed'] is True}) == 7
    base = root / 'baseline/Breathe'
    original = read('baseline/baseline.json')
    removed = read('fault/inject.json')['removed']
    added = read('repair/write.json')['added']
    assert removed['id'] == 'ie273' and removed in original['lines']
    assert added == dict(removed, id=added['id']) and added['id'] != removed['id']
    check_delta(base, root / 'fault/Breathe')
    check_delta(base, root / 'repair/Breathe', added['id'])
    expected = compare_native(base, 'baseline', original)
    assert (result['parts'], result['pins'], result['pads']) == (len(expected), 60, 65)
    for phase, stage, state in [('baseline', 'baseline', 'baseline'), ('before', 'fault', 'baseline'),
                                ('fault', 'fault', 'fault'), ('checkpoint', 'repair', 'fault'),
                                ('reopen', 'repair', 'repair')]:
        data = read(f'{stage}/{phase}.json')
        assert compare_native(root / state / 'Breathe', phase, data, broken=state == 'fault',
                              exports=root / stage / 'Breathe') == expected
        assert data['vias'] == original['vias'] and data['bomHash'] == result['bomHash']
        for kind, ext in [('sch', 'json'), ('pcb', 'json'), ('bom', 'csv')]:
            raw = (root / stage / f'{phase}-{kind}.{ext}').read_bytes()
            assert sha256(raw).hexdigest() == data[kind + 'Hash']
    pairs = [PathPair(**p) for p in PAIRS]
    states = [('baseline', 'source', 'saved_centerlines'), ('fault', 'fault', 'no_supported_chain'),
              ('repair', 'repaired', 'rounded_line_candidate')]
    for row, (stage, key, reason) in zip(delivered['reads'], states, strict=True):
        folder = root / stage / 'Breathe'
        assert snapshot(folder) == result[key]
        facts = extract(folder / 'Breathe.eprj3')
        details = path_evidence(facts, pairs)
        summary = summarize_paths(details)
        info = details[0]['endpointComparison']
        if stage == 'fault':
            verify_location(info, removed)
        else:
            assert info is None
        if stage != 'baseline':
            assert summary == result['before' if stage == 'fault' else 'after']
        assert row['stage'] == stage and row['tools'] == dict(tools=12, count=3, state='multiple')
        assert row['board']['parts'] == 21 and row['board']['pads'] == 65
        assert [p['reason'] for p in summary['paths']] == [reason, 'saved_centerlines']
        expected_paths = dict(missingPairHint=True, expected=reason, pcb=result[key][PCB],
                              lengthsMil=[p['planarLengthMil'] for p in summary['paths']])
        # The first delivery predates DSH endpoint diagnostics. Its original
        # records must still match exactly, without credit for a new live read.
        if result['zip'] != 'c22ac1b78b0c4bb5d51574893fd733882b251e5ca50460ce6add16da2b21f5cd':
            expected_paths['endpointComparison'] = json.loads(json.dumps(info))
        assert row['paths'] == expected_paths
    print('PASS offline audit', root.name, result['zip'])


def delivery(runtime):
    if not (runtime / 'package.json').is_file():
        raise ValueError('Expected a DSH runtime package with Cordis and dsh-mcp-client installed')
    build = runpy.run_path(str(ROOT / 'tools/mcp-dsh/build.py'))
    package = ROOT / 'native-replay' / build['NAME']
    build['build'](package)
    root = asyncio.run(run(package))
    result = json.loads((root / 'report.json').read_bytes())
    assert result['passed'] and result['sourceUnchanged']
    home = root / 'test-home'
    profile = home / 'profiles/headless'
    profile.mkdir(parents=True)
    env = dict(os.environ, DSH_HOME=str(home))
    for action in ('--install', '--check'):
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', root / 'rebuilt.zip',
                        action, '--profile', 'headless', '--workspace', root],
                       env=env, check=True, timeout=1300)
    rows = []
    for stage, mode, key in [('baseline', 'paths', 'source'), ('fault', 'fault', 'fault'),
                             ('repair', 'repair', 'repaired')]:
        project = stage + '/Breathe'
        assert snapshot(root / project) == result[key]
        proc = subprocess.run(['node', ROOT / 'tools/mcp-dsh/check_bridge.mjs', runtime,
                               profile / 'cordis.patch.yml', project, f'--{mode}-555'],
                              env=env, check=True, timeout=150, stdout=subprocess.PIPE, encoding='utf8')
        tools, paths, board = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith('{')]
        assert tools['count'] == 3 and tools['tools'] == 12
        assert paths['pcb'] == result[key][PCB] and paths['missingPairHint']
        assert board['pads'] == result['pads'] and board['parts'] == result['parts']
        assert snapshot(root / project) == result[key]
        rows.append(dict(stage=stage, tools=tools, paths=paths, board=board))
        print(stage, paths['expected'], paths['lengthsMil'], flush=True)
    save(root / 'delivery.json', dict(passed=True, zip=result['zip'], reads=rows))
    audit(root)
    print('PASS', root.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dsh-runtime', type=Path, help='Run native checks and test an installed DSH runtime')
    mode.add_argument('--audit', type=Path, help='Offline verification of a trusted local delivery directory')
    args = parser.parse_args()
    if args.audit:
        audit(args.audit.resolve())
    else:
        delivery(args.dsh_runtime.resolve())
