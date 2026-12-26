"""Run a sealed, single-trace M10 case on fresh copies of the public 555 board."""
import json
import argparse
import shutil
import sys
import time
from pathlib import Path

from check_m9_roundtrip import CLI, ROOT, SOURCE, snapshot
from check_path_ab import save
from m10_native import new_run, read, session_id
from tools.boardkit.m8_extract import extract
from tools.boardkit.m10_tracks import describe
from check_m10_drc import measured

TARGET = 'ie203'
NET = 'LED_A'
ORIGINAL_MIN = 5
NEW_MIN = 3
NEW_WIDTH = 4
PCB = 'pcb/Breathe.epcb2'


def cli_code(action, pcb_id, expected_width=None):
    params = json.dumps(dict(action=action, pcbId=pcb_id, target=TARGET, net=NET,
                             width=NEW_WIDTH, newMin=NEW_MIN, oldMin=ORIGINAL_MIN,
                             expectedWidth=expected_width), allow_nan=False)
    template = Path(__file__).with_name('m10_independent.js').read_text('utf8')
    return template.replace('__CLI__.args', params)


def native(root, label, folder, action, expected_width=None):
    out = root / label
    out.mkdir()
    js = out / 'invoke.js'
    data = extract(folder / 'Breathe.eprj3')
    pcb_id = data['pcbId']
    js.write_text(cli_code(action, pcb_id, expected_width), encoding='utf8')
    before = snapshot(folder)
    log = dict(sessions=[], before=before)
    cli = CLI['cli']
    try:
        with CLI['session'](folder / 'Breathe.eprj3', log) as sid:
            ready = ('const p=await eda.dmt_Project.getCurrentProjectInfo();'
                     'return !!p && await eda.dmt_Project.waitForReady(p.uuid,2000) && '
                     '(await eda.dmt_Board.getAllBoardsInfo()).length===1')
            deadline = time.monotonic() + 30
            while not cli('invoke', '--session', sid, '--code', ready):
                if time.monotonic() >= deadline:
                    raise RuntimeError('Renderer not ready')
                time.sleep(.3)
            assert snapshot(folder) == before
            result = cli('invoke', '--session', sid, '--code-file', js, '--timeout', '110000')
    finally:
        save(out / 'log.json', dict(log, after=snapshot(folder)))
    save(out / 'native.json', result)
    print(label, 'closed', flush=True)
    return result


def run():
    root = new_run()
    source_hashes = snapshot(SOURCE)
    before_board = extract(SOURCE / 'Breathe.eprj3')
    policy, lines = describe(before_board)
    assert policy['minMil'] == ORIGINAL_MIN
    selected = lines[TARGET]
    assert selected['net'] == NET and selected['layer'] == 1 and not selected['locked']
    assert selected['width'] > ORIGINAL_MIN
    save(root / 'case-lock.json', dict(source=source_hashes, target=TARGET,
         targetNet=NET, originalWidthMil=selected['width'], originalMinMil=ORIGINAL_MIN,
         candidateWidthMil=NEW_WIDTH, candidateMinMil=NEW_MIN,
         answer='depends_on_relaxation'))

    baseline = root / 'baseline' / 'Breathe'
    candidate = root / 'candidate' / 'Breathe'
    cross = root / 'candidate-original-limit' / 'Breathe'
    baseline.parent.mkdir()
    shutil.copytree(SOURCE, baseline)
    assert snapshot(baseline) == source_hashes
    native(root, 'baseline-freeze', baseline, 'freeze', selected['width'])
    frozen_hashes = snapshot(baseline)
    before_board = extract(baseline / 'Breathe.eprj3')
    policy, lines = describe(before_board)
    assert policy['minMil'] == ORIGINAL_MIN and lines[TARGET]['width'] == selected['width']
    candidate.parent.mkdir()
    shutil.copytree(baseline, candidate)
    assert snapshot(candidate) == frozen_hashes
    result_before = native(root, 'baseline-check', baseline, 'read', ORIGINAL_MIN)
    write = native(root, 'candidate-write', candidate, 'write', selected['width'])
    result_new = native(root, 'candidate-new-limit', candidate, 'read', NEW_MIN)
    cross.parent.mkdir()
    shutil.copytree(candidate, cross)
    result_old = native(root, 'candidate-old-limit', cross, 'read', ORIGINAL_MIN)

    candidate_data = extract(candidate / 'Breathe.eprj3')
    after_policy, after_lines = describe(candidate_data)
    assert after_policy['minMil'] == NEW_MIN
    assert set(lines) == set(after_lines)
    for key in lines:
        expected = dict(lines[key], width=NEW_WIDTH) if key == TARGET else lines[key]
        if key == TARGET:
            expected = dict(expected, start=[round(v, 4) for v in expected['start']],
                            end=[round(v, 4) for v in expected['end']])
        assert expected == after_lines[key], (key, expected, after_lines[key])
    assert write['saved'] and write['target'] == TARGET and write['width'] == NEW_WIDTH
    assert snapshot(SOURCE) == source_hashes

    base_cell = measured(result_before, before_board, policy)
    new_cell = measured(result_new, candidate_data, after_policy)
    old_cell = measured(result_old, candidate_data, policy)
    assert base_cell['total'] == 0
    assert new_cell['total'] == 0
    assert [r['id'] for r in old_cell['errors']] == [TARGET]
    assert old_cell['errors'][0]['widthMil'] == NEW_WIDTH
    candidate_snapshot = snapshot(candidate)
    checkpoints = {name: read(root / name / 'log.json')['after'] for name in
                   ('baseline-freeze', 'baseline-check', 'candidate-write',
                    'candidate-new-limit', 'candidate-old-limit')}
    assert all(len(read(root / name / 'log.json')['sessions']) == 1
               and session_id(root / name) for name in
               ('baseline-freeze', 'baseline-check', 'candidate-write', 'candidate-new-limit',
                'candidate-old-limit'))
    summary = dict(case='M10-independent-target-01', cli='4.1.128.eafc08c8',
                   answer='depends_on_relaxation', baseline=base_cell,
                   candidateAtNewLimit=new_cell, candidateAtOriginalLimit=old_cell,
                   sourceUnchanged=snapshot(SOURCE) == source_hashes,
                   nativeSessionsClosed=5, baselineSnapshot=frozen_hashes,
                   candidateSnapshot=candidate_snapshot, checkpoints=checkpoints)
    save(root / 'summary.json', summary)
    print('PASS', root, summary, flush=True)
    return root


def audit(root):
    root = root.resolve(strict=True)
    locked = read(root / 'case-lock.json')
    assert snapshot(SOURCE) == locked['source']
    baseline = root / 'baseline/Breathe'
    candidate = root / 'candidate/Breathe'
    baseline_data = extract(baseline / 'Breathe.eprj3')
    candidate_data = extract(candidate / 'Breathe.eprj3')
    base_policy, base_lines = describe(baseline_data)
    new_policy, new_lines = describe(candidate_data)
    assert base_policy['minMil'] == ORIGINAL_MIN and new_policy['minMil'] == NEW_MIN
    assert set(base_lines) == set(new_lines)
    for key in base_lines:
        expected = dict(base_lines[key], width=NEW_WIDTH) if key == TARGET else base_lines[key]
        if key == TARGET:
            expected = dict(expected, start=[round(v, 4) for v in expected['start']],
                            end=[round(v, 4) for v in expected['end']])
        assert expected == new_lines[key]
    cells = {
        'baseline': measured(read(root / 'baseline-check/native.json'), baseline_data, base_policy),
        'candidateAtNewLimit': measured(read(root / 'candidate-new-limit/native.json'), candidate_data, new_policy),
        'candidateAtOriginalLimit': measured(read(root / 'candidate-old-limit/native.json'), candidate_data, base_policy),
    }
    assert cells['baseline']['total'] == cells['candidateAtNewLimit']['total'] == 0
    assert [e['id'] for e in cells['candidateAtOriginalLimit']['errors']] == [TARGET]
    summary = read(root / 'summary.json')
    evidence = {
        'baseline-freeze': (locked['source'], summary['baselineSnapshot']),
        'baseline-check': (summary['baselineSnapshot'], summary['checkpoints']['baseline-check']),
        'candidate-write': (summary['baselineSnapshot'], summary['checkpoints']['candidate-write']),
        'candidate-new-limit': (summary['checkpoints']['candidate-write'], summary['candidateSnapshot']),
        'candidate-old-limit': (summary['candidateSnapshot'], summary['checkpoints']['candidate-old-limit']),
    }
    for name, (before_expected, after_expected) in evidence.items():
        log = read(root / name / 'log.json')
        assert len(log['sessions']) == 1 and log['sessions'][0]['closed']
        assert log['before'] == before_expected and log['after'] == after_expected
    assert summary['answer'] == 'depends_on_relaxation'
    assert summary['baseline'] == cells['baseline']
    assert summary['candidateAtNewLimit'] == cells['candidateAtNewLimit']
    assert summary['candidateAtOriginalLimit'] == cells['candidateAtOriginalLimit']
    print('AUDIT PASS', root, cells, flush=True)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit', type=Path)
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
    else:
        run()
