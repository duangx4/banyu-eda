"""Run and audit a sealed M10 rule-relaxation case on isolated 555 copies."""
import argparse
import json
import shutil
import time
from pathlib import Path

from check_m9_roundtrip import CLI, ROOT, SOURCE, snapshot
from check_path_ab import save
from m10_native import new_run, read, session_id
from tools.boardkit.m8_extract import extract
from tools.boardkit.m10_tracks import CELLS, describe, evaluate, load_project
from check_m10_drc import measured

TARGET = 'ie203'
NET = 'LED_A'
ORIGINAL_MIN = 5
NEW_MIN = 3
NEW_WIDTH = 4


def cli_code(action, pcb_id, min_mil=None, expected_width=None):
    params = json.dumps(dict(action=action, pcbId=pcb_id, target=TARGET, net=NET,
                             width=NEW_WIDTH, minMil=min_mil,
                             expectedWidth=expected_width), allow_nan=False)
    template = Path(__file__).with_name('m10_independent.js').read_text('utf8')
    return template.replace('__CLI__.args', params)


def native(root, label, folder, action, min_mil=None, expected_width=None):
    out = root / 'native' / label
    out.mkdir(parents=True)
    data = extract(folder / 'Breathe.eprj3')
    js = out / 'invoke.js'
    js.write_text(cli_code(action, data['pcbId'], min_mil, expected_width), encoding='utf8')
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


def read_cell(root, label, source, min_mil):
    folder = root / 'copies' / label / 'Breathe'
    folder.parent.mkdir(parents=True)
    shutil.copytree(source, folder)
    return native(root, label, folder, 'read', min_mil=min_mil)


def run():
    root = new_run()
    source_hashes = snapshot(SOURCE)
    source_data = extract(SOURCE / 'Breathe.eprj3')
    source_policy, source_lines = describe(source_data)
    assert source_policy['minMil'] == ORIGINAL_MIN
    selected = source_lines[TARGET]
    assert selected['net'] == NET and selected['layer'] == 1 and not selected['locked']
    assert selected['width'] > ORIGINAL_MIN
    save(root / 'case-lock.json', dict(source=source_hashes, target=TARGET,
         targetNet=NET, originalWidthMil=selected['width'], originalMinMil=ORIGINAL_MIN,
         candidateWidthMil=NEW_WIDTH, candidateMinMil=NEW_MIN))

    baseline = root / 'projects' / 'baseline' / 'Breathe'
    candidate = root / 'projects' / 'candidate' / 'Breathe'
    baseline.parent.mkdir(parents=True)
    shutil.copytree(SOURCE, baseline)
    fault = native(root, 'inject-and-freeze', baseline, 'fault', expected_width=selected['width'])
    frozen = snapshot(baseline)
    baseline_data = extract(baseline / 'Breathe.eprj3')
    baseline_policy, baseline_lines = describe(baseline_data)
    assert baseline_policy['minMil'] == ORIGINAL_MIN
    assert baseline_lines[TARGET]['width'] == NEW_WIDTH
    assert fault['saved'] and fault['width'] == NEW_WIDTH

    candidate.parent.mkdir(parents=True)
    shutil.copytree(baseline, candidate)
    relax = native(root, 'relax-candidate', candidate, 'relax', min_mil=NEW_MIN)
    candidate_snapshot = snapshot(candidate)
    candidate_data = extract(candidate / 'Breathe.eprj3')
    candidate_policy, candidate_lines = describe(candidate_data)
    assert candidate_policy['minMil'] == NEW_MIN
    assert set(baseline_lines) == set(candidate_lines)
    assert all(baseline_lines[key] == candidate_lines[key] for key in baseline_lines)
    assert relax['saved'] and abs(relax['minMil'] - NEW_MIN) < 1e-7

    cells_raw = {
        'oldOld': read_cell(root, 'old-old', baseline, ORIGINAL_MIN),
        'oldNew': read_cell(root, 'old-new', baseline, NEW_MIN),
        'newOld': read_cell(root, 'new-old', candidate, ORIGINAL_MIN),
        'newNew': read_cell(root, 'new-new', candidate, NEW_MIN),
    }
    cells = {}
    for name, result in cells_raw.items():
        board = baseline_data if name.startswith('old') else candidate_data
        policy = baseline_policy if name.endswith('Old') else candidate_policy
        cells[name] = measured(result, board, policy)
    assert [cells[key]['total'] for key in CELLS] == [1, 0, 1, 0]
    assert cells['oldOld']['errors'] == cells['newOld']['errors'] == [
        dict(id=TARGET, layer=1, widthMil=NEW_WIDTH)]
    assert cells['oldNew']['errors'] == cells['newNew']['errors'] == []

    pair = load_project(baseline), load_project(candidate)
    cross_record = {key: value for key, value in evaluate(pair).items()
                    if key in ('oldProject', 'newProject', 'oldPcb', 'newPcb')}
    cross_record.update(format='banyu.track/1', cli='4.1.128.eafc08c8', cells=cells)
    cross_result = evaluate(pair, cross_record)
    assert cross_result['result'] == 'depends_on_relaxation'
    save(root / 'candidate.track-cross.json', cross_record)

    sessions = ['inject-and-freeze', 'relax-candidate', 'old-old', 'old-new', 'new-old', 'new-new']
    checkpoints = {name: read(root / 'native' / name / 'log.json')['after'] for name in sessions}
    for name in sessions:
        assert session_id(root / 'native' / name)
    summary = dict(case='M10-independent-target-01', cli='4.1.128.eafc08c8',
                   answer='depends_on_relaxation', cells=cells, crossResult=cross_result['result'],
                   sourceUnchanged=snapshot(SOURCE) == source_hashes, nativeSessionsClosed=len(sessions),
                   frozenBaseline=frozen, candidateSnapshot=candidate_snapshot, checkpoints=checkpoints)
    save(root / 'summary.json', summary)
    print('PASS', root, summary, flush=True)
    return root


def audit(root):
    root = root.resolve(strict=True)
    locked = read(root / 'case-lock.json')
    assert snapshot(SOURCE) == locked['source']
    baseline = root / 'projects/baseline/Breathe'
    candidate = root / 'projects/candidate/Breathe'
    baseline_data = extract(baseline / 'Breathe.eprj3')
    candidate_data = extract(candidate / 'Breathe.eprj3')
    base_policy, base_lines = describe(baseline_data)
    new_policy, new_lines = describe(candidate_data)
    assert base_policy['minMil'] == ORIGINAL_MIN and new_policy['minMil'] == NEW_MIN
    assert base_lines.keys() == new_lines.keys()
    assert all(base_lines[key] == new_lines[key] for key in base_lines)
    cells = {}
    for name, folder_name in (('oldOld', 'old-old'), ('oldNew', 'old-new'),
                              ('newOld', 'new-old'), ('newNew', 'new-new')):
        board = baseline_data if name.startswith('old') else candidate_data
        policy = base_policy if name.endswith('Old') else new_policy
        cells[name] = measured(read(root / 'native' / folder_name / 'native.json'), board, policy)
    assert [cells[key]['total'] for key in CELLS] == [1, 0, 1, 0]
    assert cells['oldOld']['errors'] == cells['newOld']['errors'] == [
        dict(id=TARGET, layer=1, widthMil=NEW_WIDTH)]
    assert cells['oldNew']['errors'] == cells['newNew']['errors'] == []
    summary = read(root / 'summary.json')
    assert summary['cells'] == cells and summary['answer'] == 'depends_on_relaxation'
    assert summary['crossResult'] == 'depends_on_relaxation'
    evidence = {
        'inject-and-freeze': (locked['source'], summary['frozenBaseline']),
        'relax-candidate': (summary['frozenBaseline'], summary['candidateSnapshot']),
        'old-old': (summary['frozenBaseline'], summary['checkpoints']['old-old']),
        'old-new': (summary['frozenBaseline'], summary['checkpoints']['old-new']),
        'new-old': (summary['candidateSnapshot'], summary['checkpoints']['new-old']),
        'new-new': (summary['candidateSnapshot'], summary['checkpoints']['new-new']),
    }
    for name, (before, after) in evidence.items():
        log = read(root / 'native' / name / 'log.json')
        assert len(log['sessions']) == 1 and log['sessions'][0]['closed']
        assert log['before'] == before and log['after'] == after
    pair = load_project(baseline), load_project(candidate)
    cross = read(root / 'candidate.track-cross.json')
    assert evaluate(pair, cross)['result'] == summary['crossResult']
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
