"""Opt-in native 555 fault, CLI repair and fresh-session verification. Never accepts a project path."""
import argparse
import asyncio
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil
import sys
import time

from check_mcp_stdio import ROOT, PROJECT, ClientSession, StdioServerParameters, stdio_client, snapshot
from tools.boardkit.m8_extract import extract

if not __debug__:
    raise RuntimeError('Native integration checks require assertions')

CLI = runpy.run_path(str(ROOT / 'tools/verify-cli.py'))
PCB = 'pcb/Breathe.epcb2'
PINNED = 'e458b4a12ee573cf4d6d6b12c17b22d5f766b7c0a463f4db908daac240d90a54'
SOURCE = ROOT / PROJECT
PAIRS = [dict(start='U2.8', end=end) for end in ('C5.1', 'C7.1')]


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')


def native(folder, phase, report, repair=None):
    before = snapshot(folder)
    script = Path(__file__).with_name('m9_roundtrip.js')
    if repair:
        target, expected = ('fault', 'source') if repair['inject'] else ('repair', 'fault')
        assert folder == Path(report['root']) / target / 'Breathe'
        assert before == report[expected]
        # Avoid Windows command-line length limits. Only the pinned fixture supplies these values.
        code = script.read_text(encoding='utf8').replace('__CLI__.args', json.dumps(dict(repair=repair)))
        script = folder.parent / 'write.js'
        script.write_text(code, encoding='utf8')
    cli = CLI['cli']
    with CLI['session'](folder / 'Breathe.eprj3', report) as sid:
        report['sessions'][-1]['phase'] = phase
        assert snapshot(folder) == before and snapshot(SOURCE) == report['source']
        ready = ('const p=await eda.dmt_Project.getCurrentProjectInfo();'
                 'return !!p && await eda.dmt_Project.waitForReady(p.uuid,2000) && '
                 '(await eda.dmt_Board.getAllBoardsInfo()).length===1')
        deadline = time.monotonic() + 30
        while not cli('invoke', '--session', sid, '--code', ready):
            if time.monotonic() >= deadline:
                raise RuntimeError('Project tree unavailable')
            time.sleep(.3)
        assert snapshot(folder) == before
        data = cli('invoke', '--session', sid, '--code-file', script, '--args', '{}', '--timeout', '110000')
    for key, ext in [('sch', 'json'), ('pcb', 'json'), ('bom', 'csv')]:
        if key in data:
            raw = base64.b64decode(data.pop(key), validate=True)
            (folder.parent / f'{phase}-{key}.{ext}').write_bytes(raw)
            data[key + 'Hash'] = sha256(raw).hexdigest()
    save(folder.parent / (phase + '.json'), data)
    if not repair:
        assert snapshot(folder) == before
        print(phase, 'ERC', len(data['erc']), 'DRC', data['detailed']['totalCount'], 'groups',
              [g['count'] for g in data['detailed']['groups']], flush=True)
    return data


def inventory(folder, phase):
    def read(kind):
        data = json.loads((folder.parent / f'{phase}-{kind}.json').read_bytes())
        parts = {}
        for c in data['components'].values():
            ref = c['props']['Designator']
            assert ref not in parts
            pins = sorted((str(i['number']), i['net']) for i in c['pinInfoMap'].values())
            parts[ref] = (c['props']['Footprint'], pins)
        return parts

    sch, pcb = read('sch'), read('pcb')
    assert len(sch) == len(pcb) == 21
    assert pcb['SW1'][1].count(('', '')) == 1
    pcb['SW1'][1].remove(('', ''))
    assert sch == pcb
    pins = [(ref, number, net) for ref, (_, rows) in sch.items() for number, net in rows]
    assert len(pins) == len(set(pins)) == 60 and all(n for _, n, _ in pins)
    return sch, set(pins)


def compare_native(folder, phase, data, *, broken=False, exports=None):
    detail = data['detailed']
    assert not data['erc'] and len(detail['groups']) == 8 and detail['failedItems'] == 0
    if broken:
        assert detail['state'] == 'failed' and detail['totalCount'] == 2
        group, = data['drc']
        net, = group['list']
        assert group['name'] == 'Connection Error' and net['name'] == 'VLED'
        assert sorted(r['objs'] for r in net['list']) == [['ie270'], ['ie72ie30']]
    else:
        assert detail['state'] == 'passed' and detail['totalCount'] == 0 and not data['drc']
        assert not any(g['count'] for g in detail['groups'])
    parts, pins = inventory(exports or folder, phase)
    saved = extract(folder / 'Breathe.eprj3')
    assert saved['savedEvidence']['freshness'] == 'unknown'
    objects = saved['objects']
    pads = [(o['ref'], o['pin'], o['net']) for o in objects if o['kind'] == 'pad']
    assert len(pads) == 65 and pads.count(('SW1', '', '')) == 2 and pads.count(('J1', 'SH', 'GND')) == 4
    assert set(pads) == pins | {('SW1', '', '')}
    for kind, key, size in [('trace', 'lines', 134 - int(broken)), ('via', 'vias', 15)]:
        expect = {o['id']: o for o in objects if o['kind'] == kind}
        assert len(expect) == len(data[key]) == size
        for live in data[key]:
            obj = expect.pop(live['id'])
            for field, value in live.items():
                raw = obj[field]
                if isinstance(value, list):
                    assert all(abs(a - b) < 1e-6 for a, b in zip(value, raw, strict=True))
                elif field in ('diameter', 'holeDiameter'):
                    assert abs(raw - value) <= .05  # CLI getter exposes tenths of a mil on this board.
                elif type(value) is float:
                    assert abs(raw - value) < 1e-6
                else:
                    assert raw == value
    return parts


def command(data, expected, inject):
    return dict(line=expected, expectedLines=data['lines'], project=data['project'], inject=inject)


def fresh_copy(src, dest, expected):
    assert not dest.exists() and snapshot(src) == expected
    shutil.copytree(src, dest)
    assert snapshot(dest) == expected


def stage_fault(root, report):
    baseline, broken = root / 'baseline/Breathe', root / 'fault/Breathe'
    fresh_copy(SOURCE, baseline, report['source'])
    clean = native(baseline, 'baseline', report)
    parts = compare_native(baseline, 'baseline', clean)
    fresh_copy(SOURCE, broken, report['source'])
    initial = native(broken, 'before', report)
    assert compare_native(broken, 'before', initial) == parts
    assert initial['lines'] == clean['lines'] and initial['bomHash'] == clean['bomHash']
    expected, = [r for r in initial['lines'] if r['id'] == 'ie273']
    assert expected['locked'] is False
    native(broken, 'inject', report, command(initial, expected, True))
    report['fault'] = snapshot(broken)
    fault = native(broken, 'fault', report)
    assert fault['project'] == initial['project'] and fault['bomHash'] == clean['bomHash']
    assert compare_native(broken, 'fault', fault, broken=True) == parts
    return clean, parts, expected


def check_delta(baseline, folder, added=None):
    def objects(path):
        rows = extract(path / 'Breathe.eprj3')['objects']
        result = {(r['kind'], r['id']): r for r in rows}
        assert len(result) == len(rows)
        return result

    original, current = objects(baseline), objects(folder)
    target = original.pop(('trace', 'ie273'))
    if added:
        actual = current.pop(('trace', added))
        for field in ('start', 'end', 'bbox'):
            tolerance = .0000751 if field == 'bbox' else .0000501
            assert all(abs(u - v) <= tolerance for u, v in zip(target.pop(field), actual.pop(field), strict=True))
        assert round(target.pop('width'), 4) == actual.pop('width')
        assert actual.pop('id') == added and target.pop('id') == 'ie273' and actual == target
    assert original == current
    source, after = snapshot(baseline), snapshot(folder)
    assert source.keys() == after.keys() and source[PCB] != after[PCB]
    assert all(v == after[k] for k, v in source.items() if k not in (PCB, 'Breathe.eprj3'))


async def verify(root, report, server):
    clean, parts, expected = stage_fault(root, report)
    baseline, broken, folder = [root / name / 'Breathe' for name in ('baseline', 'fault', 'repair')]
    check_delta(baseline, broken)
    fresh_copy(broken, folder, report['fault'])
    initial = native(folder, 'checkpoint', report)
    assert compare_native(folder, 'checkpoint', initial, broken=True) == parts
    assert initial['lines'] == [r for r in clean['lines'] if r != expected]
    assert initial['vias'] == clean['vias'] and initial['bomHash'] == clean['bomHash']
    params = StdioServerParameters(command=sys.executable, cwd=server, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(folder)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def observe():
            reply = await client.call_tool('banyu_pcb_context', dict(path_pairs=PAIRS, paths_only=True))
            ctx = reply.structuredContent
            assert not reply.isError and ctx and ctx.get('applied', False) is False
            if ctx['status'] == 'available':
                assert ctx['applied'] is False and ctx['savedEvidence']['freshness'] == 'unknown'
            return ctx

        fault = await observe()
        assert fault['status'] == 'available' and fault['pcbSha256'] == report['fault'][PCB]
        missing, far = fault['pathSummary']['paths']
        assert missing['status'] == 'unknown' and missing['reason'] == 'no_supported_chain'
        assert far['status'] == 'chain_found' and far['layerChanges'] == 2
        write = native(folder, 'write', report, command(initial, expected, False))
        stale = await observe()
        assert stale['status'] == 'stale' and not stale.get('pathSummary')
        final = native(folder, 'reopen', report)
        assert compare_native(folder, 'reopen', final) == parts
        assert final['project'] == initial['project'] == write['project']
        assert final['board'] == clean['board'] == write['board'] and final['page'] == clean['page']
        assert final['bomHash'] == clean['bomHash'] and final['vias'] == clean['vias']
        added = write['added']['id']
        check_delta(baseline, folder, added)
        rebound = await client.call_tool('banyu_open_project', dict(project=str(folder)))
        assert rebound.structuredContent['status'] == 'bound'
        fixed = await observe()
        assert fixed['status'] == 'available' and fixed['pcbSha256'] == snapshot(folder)[PCB]
        assert fixed['savedEvidence']['freshness'] == 'unknown'
        assert fixed['pathSummary']['electricalConnectivityVerified'] is False
        near, intact = fixed['pathSummary']['paths']
        assert intact == far and near['orderedIds'] == ['ie281', added, 'ie270']
        assert near['reason'] == 'rounded_line_candidate'
        assert abs(near['planarLengthMil'] - 108.152816) < .00015
        assert abs(far['planarLengthMil'] - 736.944044) < 1e-5
        assert abs(near['minTraceWidthMil'] * .0254 - .27) < 1e-6
        report.update(repaired=snapshot(folder), before=fault['pathSummary'], after=fixed['pathSummary'],
                      staleRejected=True, bomHash=clean['bomHash'], parts=len(parts), pins=60, pads=65)
    assert snapshot(broken) == report['fault'] and snapshot(baseline) == report['source']


async def run(package):
    root = ROOT / 'native-replay/m9-roundtrip' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root.mkdir(parents=True)
    print('run', root.name, flush=True)
    report = dict(root=str(root), source=snapshot(SOURCE), sessions=[], passed=False)
    assert report['source'][PCB] == PINNED
    try:
        server = ROOT
        if package:
            from zipfile import ZipFile
            rebuilt = root / 'rebuilt.zip'
            runpy.run_path(str(ROOT / 'tools/mcp-dsh/build.py'))['build'](rebuilt)
            assert rebuilt.read_bytes() == package.read_bytes()
            report['zip'] = sha256(rebuilt.read_bytes()).hexdigest()
            server = root / 'server'
            with ZipFile(rebuilt) as archive:
                assert archive.testzip() is None
                archive.extractall(server)
        await verify(root, report, server)
        assert len({s['sessionId'] for s in report['sessions']}) == len(report['sessions']) == 7
        assert all(s['closed'] for s in report['sessions'])
        report['passed'] = True
    finally:
        report['sourceUnchanged'] = snapshot(SOURCE) == report['source']
        report['passed'] &= report['sourceUnchanged']
        save(root / 'report.json', report)
        assert report['sourceUnchanged']
    print('PASS', report['repaired'][PCB], report['after']['paths'][0]['orderedIds'])
    return root


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', action='store_true', required=True, help='Use the installed lceda-pro CLI')
    parser.add_argument('--zip', type=Path, help='Verify the local candidate against a fresh source build')
    asyncio.run(run(parser.parse_args().zip))
