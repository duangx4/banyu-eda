"""Official SDK demonstration on a disposable copy of the public 555 exercise."""
import argparse
import asyncio
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from jsonschema import validate

from check_mcp_stdio import ROOT, PROJECT, ClientSession, StdioServerParameters, stdio_client, snapshot
from path_choice_cases import line, materialize, pad, via


PAIRS = [('U2.8', 'C5.1'), ('U2.8', 'C7.1'), ('U2.1', 'C5.2'), ('U2.1', 'C7.2'),
         ('J1.SH', 'C5.2'), ('U2.8', 'C5.2'), ('ie72:ie30', 'ie81:ie7')]


async def check(root, folder, roundtrip=None):
    before = snapshot(folder)
    params = StdioServerParameters(command=sys.executable, cwd=root, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(folder)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 12 and all(t.annotations.readOnlyHint for t in tools)
        tool, = [t for t in tools if t.name == 'banyu_pcb_context']
        assert '批量计算最短走线路径' in tool.description
        assert 'paths_only=true' in tool.description and 'path_pairs' in tool.description
        assert '不证明导通' in tool.description
        pairs = [dict(start=a, end=b) for a, b in PAIRS]
        args = dict(path_pairs=pairs, kind='pad', net='CTRL', limit=1)
        validate(args, tool.inputSchema)
        for invalid in ([], pairs * 2, [dict(start='U2.8')], [dict(start='U2.8', end='C5.1', net='X')]):
            assert (await client.call_tool(tool.name, dict(path_pairs=invalid))).isError

        async def observe(params=args):
            reply = await client.call_tool(tool.name, params)
            assert not reply.isError, reply.content
            ctx = reply.structuredContent
            validate(ctx, tool.outputSchema)
            return ctx

        ctx = await observe()
        assert ctx['status'] == 'available' and ctx['applied'] is False
        assert ctx['pcbSha256'] == before['pcb/Breathe.epcb2']
        assert ctx['savedEvidence']['freshness'] == 'unknown'
        assert len(ctx['objects']) == 1 and ctx['objects'][0]['net'] == 'CTRL'
        paths = ctx['pathEvidence']
        compact = dict(path_pairs=pairs, paths_only=True)
        brief = await observe(compact)
        assert brief['status'] == 'available' and brief['applied'] is False
        assert brief['savedEvidence'] == ctx['savedEvidence'] and brief['pcbSha256'] == ctx['pcbSha256']
        assert not brief.get('objects') and not brief.get('pathEvidence')
        assert brief['pathSummary']['electricalConnectivityVerified'] is False
        for full, item in zip(paths, brief['pathSummary']['paths'], strict=True):
            assert 'endpointComparison' not in item
            assert item['orderedIds'] == [s['id'] for s in full['steps']]
            for key in ('status', 'reason', 'net', 'planarLengthMil', 'layerChanges',
                        'minTraceWidthMil', 'narrowestTraceIds'):
                assert item[key] == full[key]
        for invalid in (dict(paths_only=True), dict(compact, net='CTRL'), dict(compact, include_review=True),
                        dict(compact, region=[]), dict(compact, limit=1), dict(compact, include_svg=True)):
            assert (await observe(invalid))['status'] == 'unavailable'
        assert (await client.call_tool(tool.name, dict(compact, paths_only='true'))).isError
        for row in paths:
            assert row['electricalConnectivityVerified'] is False
            print(row['start']['selector'], '->', row['end']['selector'], row['reason'],
                  row['planarLengthMil'], row['layerChanges'], [s['id'] for s in row['steps']])
        near, far, ground, unresolved, repeated, other, by_id = paths
        for row, ids, length, changes in (
            (near, 'ie281 ie273 ie270', 108.152816, 0),
            (far, 'ie281 ie274 ie285 ie287 ie286 ie283 ie278 ie276 ie280 ie277 ie272', 736.944044, 2),
            (ground, 'ie235 ie228 ie248 ie259 ie217', 535.045362, 0),
        ):
            assert row['status'] == 'chain_found' and row['layerChanges'] == changes
            assert [s['id'] for s in row['steps']] == ids.split()
            assert abs(row['planarLengthMil'] - length) < 1e-5
            assert abs(row['minTraceWidthMil'] * 0.0254 - 0.27) < 1e-6
        assert by_id['steps'] == near['steps']
        assert unresolved['status'] == 'unknown' and not unresolved['steps']
        info = unresolved['endpointComparison']
        assert info['status'] == 'unique' and abs(info['separationMil'] - .002783885) < 1e-8
        assert info['startSide']['traceIds'] == ['ie220', 'ie225']
        assert info['endSide']['traceIds'] == ['ie230']
        assert all(p.get('endpointComparison') is None for p in (near, far, ground, repeated, other, by_id))
        assert repeated['reason'] == 'ambiguous_pad' and repeated['start']['candidateCount'] == 4
        assert other['status'] == 'different_nets' and not other['steps']
        assert before == snapshot(folder)
        if roundtrip:
            # Swap in a saved native fault copy, keeping the bound temporary path.
            shutil.copytree(roundtrip / 'fault/Breathe', folder, dirs_exist_ok=True)
        else:
            # Offline parser fixture only, never open this mutation in EDA.
            pcb = folder / 'pcb/Breathe.epcb2'
            lines = pcb.read_bytes().splitlines(keepends=True)
            pcb.write_bytes(b''.join(line for line in lines if b'"id":"ie273"' not in line))
        stale = await observe()
        assert stale['status'] == 'stale' and not stale.get('pathEvidence')
        stale_brief = await observe(compact)
        assert stale_brief['status'] == 'stale' and not stale_brief.get('pathSummary')
        rebound = await client.call_tool('banyu_open_project', dict(project=str(folder)))
        assert rebound.structuredContent['status'] == 'bound', rebound.content
        changed = await observe()
        assert changed['pcbSha256'] != ctx['pcbSha256']
        broken, intact = changed['pathEvidence'][:2]
        assert broken['status'] == 'unknown' and broken['net'] == 'VLED' and not broken['steps']
        location = broken['endpointComparison']
        assert location['status'] == 'unique' and location['sameLayerPairs'] == 28
        assert location['startSide']['traceIds'] == ['ie274', 'ie281']
        assert location['endSide']['traceIds'] == ['ie270']
        assert abs(location['separationMil'] - 47.32604441) < 1e-6
        assert changed['pathEvidence'][3] == unresolved
        print('Endpoint separation (mil), VLED / GND:', location['separationMil'], info['separationMil'])
        assert intact == far
        print('SHA256', ctx['pcbSha256'], 'stale and rebind checks passed')
        return ctx


async def check_centers(root, folder):
    # Both components mount on top. Only the bottom LINE reaches the second via.
    materialize(folder, dict(pads=[pad('J1', 40, 60), pad('J2', 160, 60)],
                             lines=[line('top', [40, 60], [70, 60], 8),
                                    line('bottom', [70, 60], [100, 60], 8, 2)],
                             vias=[via('feed', 70, 60), via('v', 100, 60)]))
    before = snapshot(folder)
    params = StdioServerParameters(command=sys.executable, cwd=root, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(folder)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tool, = [t for t in (await client.list_tools()).tools if t.name == 'banyu_pcb_context']
        reply = await client.call_tool(tool.name, dict(path_pairs=[dict(start='J1.1', end='J2.1')]))
        assert not reply.isError, reply.content
        ctx = reply.structuredContent
        validate(ctx, tool.outputSchema)
        assert ctx['pcbSha256'] == before['pcb/Test.epcb2'] and ctx['applied'] is False
        path, = ctx['pathEvidence']
        assert path['status'] == 'unknown' and not path['steps'] and not path['electricalConnectivityVerified']
        info = path['endpointComparison']
        assert info['status'] == 'unique' and abs(info['separationMil'] - 60) < 1e-9
        assert info['startSide'] == dict(kind='via', id='v', layer=1, pointMil=[100, 60])
        assert info['endSide'] == dict(kind='pad', id='J2:pad', layer=1, pointMil=path['end']['centerMil'])
        assert abs(info['endSide']['pointMil'][0] - 160) < 1e-9 and info['endSide']['pointMil'][1] == 60
    assert before == snapshot(folder)
    print('Unmatched via and pad centres passed')


async def main(package, html, roundtrip=None):
    original = snapshot(ROOT / PROJECT)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / 'Breathe'
        shutil.copytree(ROOT / PROJECT, folder)
        root = ROOT
        if package:
            root = Path(tmp) / 'server'
            with ZipFile(package) as archive:
                assert archive.testzip() is None
                archive.extractall(root)
        ctx = await check(root, folder, roundtrip)
        await check_centers(root, Path(tmp) / 'centers')
    assert snapshot(ROOT / PROJECT) == original
    if html:
        from m9_path_demo import render_demo
        output = ROOT / 'native-replay' / 'M9-paths.html'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(render_demo(ctx), encoding='utf8')
        print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zip', type=Path)
    parser.add_argument('--roundtrip', type=Path, help='Use a trusted local native 555 fault record')
    parser.add_argument('--html', action='store_true', help='Write the verified 555 example to native-replay')
    args = parser.parse_args()
    asyncio.run(main(args.zip, args.html, args.roundtrip))
