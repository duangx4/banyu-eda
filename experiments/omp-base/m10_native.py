"""Only the pinned, self-authored RailCheck development board can enter this lab."""
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import time

from check_m9_roundtrip import CLI, ROOT, extract, snapshot
from check_path_ab import save

PROJECT = 'RailCheck.eprj3'
PCB = 'pcb/PCB1.epcb2'
PINNED = {
    PROJECT: '398b2d84128f87c0b5fe7755698f82a40c6fb1f9ffdedc3922822e42e61f0673',
    PCB: '911414b7326e89abbf9f6364373e731b545ad81f5a7339f1836793d0283d4332',
    'sch/Schematic1/P1.esch2': 'f90f5e94f682cabe3a7b955d8d52f96d17821047674ed25d79737556576e9c69',
    'sch/Schematic1/Schematic1.ecfg': 'ff8ddee06af7bb0a413591a956bc849abf7ca1d25cfd35c7851fb8cd258b311f',
}
LAB = ROOT / 'native-replay/m10'
if not __debug__:
    raise RuntimeError('Assertions required')


def read(path):
    return json.loads(path.read_bytes())


def new_run():
    root = LAB / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    assert root.resolve() == root
    root.mkdir(parents=True)
    print('run', root, flush=True)
    return root


def clone(source, dest):
    assert dest.resolve() == dest and dest.is_relative_to(LAB)
    assert not dest.exists() and not dest.is_relative_to(source)
    assert all(not p.is_symlink() and not p.is_junction() for p in source.rglob('*'))
    assert snapshot(source) == PINNED
    shutil.copytree(source, dest)
    assert snapshot(dest) == PINNED


def cli_script(change):
    script = Path(__file__).with_name('m10_rail.js')
    params = json.dumps(dict(change=change), allow_nan=False)
    return script.read_text('utf8').replace('__CLI__.args', params)


def native(folder, phase, change=None):
    assert folder.resolve() == folder and folder.is_relative_to(LAB)
    assert folder.name == 'RailCheck' and phase in ('baseline', 'write', 'reopen')
    assert (phase == 'write') == bool(change)
    before = snapshot(folder)
    if phase != 'reopen':
        assert before == PINNED
    output = folder.parent / phase
    output.mkdir()
    js = output / 'invoke.js'
    js.write_text(cli_script(change), encoding='utf8')
    cli = CLI['cli']
    log = dict(sessions=[], before=before)
    try:
        with CLI['session'](folder / PROJECT, log) as sid:
            deadline = time.monotonic() + 30
            ready = ('const p=await eda.dmt_Project.getCurrentProjectInfo();'
                     'return !!p && await eda.dmt_Project.waitForReady(p.uuid,2000) && '
                     '(await eda.dmt_Board.getAllBoardsInfo()).length===1')
            while not cli('invoke', '--session', sid, '--code', ready):
                if time.monotonic() > deadline:
                    raise RuntimeError('Renderer not ready')
                time.sleep(.3)
            assert snapshot(folder) == before
            data = cli('invoke', '--session', sid, '--code-file', js, '--timeout', '110000')
    finally:
        save(output / 'log.json', dict(log, after=snapshot(folder)))
    if not change:
        assert snapshot(folder) == before
        for key in ('sch', 'pcb', 'bom'):
            raw = base64.b64decode(data.pop(key), validate=True)
            (output / key).write_bytes(raw)
            data[key + 'Hash'] = sha256(raw).hexdigest()
    save(output / 'result.json', data)
    status = 'saved' if change else f"DRC {data['detailed']['totalCount']}"
    print(phase, len(data['lines']), status, flush=True)
    return data


def inventory(path):
    data = read(path)
    parts = {}
    for obj in data['components'].values():
        ref = obj['props']['Designator']
        assert ref and ref not in parts
        pins = sorted((str(pin['number']), pin['net']) for pin in obj['pinInfoMap'].values())
        assert pins and all(pin and net for pin, net in pins)
        parts[ref] = (obj['props']['Footprint'], pins)
    assert len(parts) == 7 and sum(len(x[1]) for x in parts.values()) == 15
    return parts


def session_id(out):
    log = read(out / 'log.json')
    session, = log['sessions']
    assert session['closed'] is True
    return session['sessionId']


def objects(folder):
    data = extract(folder / PROJECT)
    assert data['savedEvidence']['freshness'] == 'unknown'
    rows = [o for o in data['objects'] if o['kind'] != 'poured']
    table = {(o['kind'], o['id']): o for o in rows}
    assert len(table) == len(rows)
    return table


def equivalent(actual, expected):
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.keys() == expected.keys()
                and all(equivalent(actual[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(equivalent(a, b) for a, b in zip(actual, expected)))
    if type(expected) in (int, float):
        return type(actual) in (int, float) and abs(actual - expected) < 1e-8
    return type(actual) == type(expected) and actual == expected


def verify_read(folder, phase):
    out = folder.parent / phase
    assert (out / 'invoke.js').read_text('utf8') == cli_script(None)
    data = read(out / 'result.json')
    log = read(out / 'log.json')
    assert log['before'] == log['after'] == snapshot(folder)
    session_id(out)
    for key in ('sch', 'pcb', 'bom'):
        assert sha256((out / key).read_bytes()).hexdigest() == data[key + 'Hash']
    parts = inventory(out / 'sch')
    assert parts == inventory(out / 'pcb')
    saved = objects(folder)
    pads = sorted((o['ref'], o['pin'], o['net']) for o in saved.values() if o['kind'] == 'pad')
    assert pads == sorted((ref, pin, net) for ref, (_, pins) in parts.items() for pin, net in pins)
    traces = {i: o for (k, i), o in saved.items() if k == 'trace'}
    assert len(traces) == len(data['lines']) == 14
    for line in data['lines']:
        actual = traces.pop(line['id'])
        assert all(equivalent(actual[k], v) for k, v in line.items())
    detail = data['detailed']
    assert len(detail['groups']) == 8 and detail['failedItems'] == 0
    assert len(data['fills']) == 2
    assert all(sum(bool(o['fill'] and o['path']['complexPolygon']) for o in layer) == 1
               for layer in data['fills'])
    return data


def clean(data):
    d = data['detailed']
    return (data['erc'] == data['drc'] == [] and d['state'] == 'passed' and d['totalCount'] == 0
            and d['failedItems'] == 0 and not d['violations'] and len(d['groups']) == 8
            and not any(g['count'] for g in d['groups']))


def checkpoint(base, folder, change):
    original = verify_read(base, 'baseline')
    out = folder.parent / 'baseline'
    assert (out / 'invoke.js').read_text('utf8') == cli_script(None)
    current = read(out / 'result.json')
    log = read(out / 'log.json')
    assert log['before'] == log['after'] == PINNED
    assert clean(current) and current['detailed']['failedItems'] == 0
    assert current['lines'] == change['before'] == original['lines']
    assert current['board'] == original['board'] and current['page'] == original['page']
    assert current['bomHash'] == original['bomHash']
    assert equivalent(current['fills'], original['fills'])
    for key in ('sch', 'pcb', 'bom'):
        assert sha256((out / key).read_bytes()).hexdigest() == current[key + 'Hash']
    assert inventory(out / 'sch') == inventory(out / 'pcb') == inventory(base.parent / 'baseline/sch')
    return dict(change, project=current['project'])


def verify_revision(base, folder, change):
    old = verify_read(base, 'baseline')
    saved = verify_read(folder, 'reopen')
    out = folder.parent / 'write'
    assert (out / 'invoke.js').read_text('utf8') == cli_script(change)
    write = read(out / 'result.json')
    log = read(out / 'log.json')
    assert log['before'] == snapshot(base) == PINNED and log['after'] == snapshot(folder)
    assert log['after'].keys() == PINNED.keys() and log['after'][PCB] != PINNED[PCB]
    assert all(log['after'][k] == v for k, v in PINNED.items() if k.startswith('sch/'))
    assert len({session_id(base.parent / 'baseline'), session_id(folder.parent / 'baseline'),
                session_id(out), session_id(folder.parent / 'reopen')}) == 4
    for key in ('board', 'page'):
        assert old[key] == write[key] == saved[key]
    assert old['bomHash'] == saved['bomHash']
    project, revised = read(base / PROJECT), read(folder / PROJECT)
    for meta in (project, revised):
        pcb = meta['profile']['pcbs'][old['board']]
        assert pcb.pop('version') == str(pcb.pop('updateTime'))
    assert project == revised
    assert inventory(base.parent / 'baseline/sch') == inventory(folder.parent / 'reopen/sch')
    assert checkpoint(base, folder, change) == change
    assert change['project'] == write['project'] == saved['project']
    assert equivalent(write['fills'], saved['fills'])
    expected = [dict(o, width=change['width']) if o['id'] in change['ids'] else o for o in old['lines']]
    assert equivalent(write['lines'], expected)
    assert equivalent(saved['lines'], expected)
    a, b = objects(base), objects(folder)
    for ident in change['ids']:
        left, right = a['trace', ident], b['trace', ident]
        assert equivalent(right['width'], change['width'])
        assert left.pop('width') != right.pop('width')
        left.pop('bbox')
        right.pop('bbox')
    assert a == b
    return saved
