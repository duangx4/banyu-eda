"""Exercise saved-record variants over the actual MCP stdio transport."""
import asyncio
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import validate
from check_mcp_stdio import ROOT, PROJECT, ClientSession, StdioServerParameters, stdio_client, snapshot


def fixture(folder, n):
    shutil.copytree(ROOT / PROJECT, folder)
    path = folder / 'pcb/Breathe.epcb2'
    lines = path.read_bytes().splitlines(keepends=True)
    start = max(i for i, line in enumerate(lines) if line.startswith(b'{"type":"LAYER_PHYS"'))
    for i in range(start, -1, -1):
        if not lines[i].startswith(b'{"type":"LAYER_PHYS"'):
            break
        header = json.loads(lines[i].split(b'||')[0])
        layer = json.loads(header['id'])[1]
        lines[i] = b''
        if layer <= n:
            row = dict(zIndex=layer, thickness=0 if n == 2 else 0.2, permittivity=4, lossTangent=0.02)
            lines[i] = (json.dumps(header, separators=(',', ':')) + '||' + json.dumps(row) + '|\n').encode()
    if n == 2:
        index, = [i for i, line in enumerate(lines) if b'"stroMin"' in line and b'TRACK' in line]
        head, body = lines[index].split(b'||')
        rule = json.loads(body.rsplit(b'|', 1)[0])
        del rule['ruleContext']['track']['content'][0]['stroMin']
        lines[index] = head + b'||' + json.dumps(rule).encode() + b'|\n'

    def add(kind, ident, **row):
        header = dict(type=kind, ticket=10000 + len(lines), id=ident)
        lines.append((json.dumps(header, separators=(',', ':')) + '||' + json.dumps(row) + '|\n').encode())

    lines.append(b'\n')
    for layer in (1, 2):
        add('POUR', f'p{layer}', layerId=layer, path=[])
    for ident in (['p2', 'orphan'] if n == 2 else ['p1', 'p2']):
        add('POURED', json.dumps(['POURED', ident]), pourFill=[dict(fill=ident == 'p1', path=[])])
    path.write_bytes(b''.join(lines))


async def check(folder, n):
    fixture(folder, n)
    before = snapshot(folder)
    params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(folder)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tool, = [t for t in (await client.list_tools()).tools if t.name == 'banyu_pcb_context']
        assert tool.annotations.readOnlyHint and 'savedEvidence' in tool.outputSchema['properties']
        reply = await client.call_tool(tool.name, {'kind': 'pad', 'limit': 1, 'include_review': True})
        assert not reply.isError, reply.content
        ctx = reply.structuredContent
        validate(ctx, tool.outputSchema)
        assert ctx['status'] == 'available' and not ctx['applied'], ctx.get('message')
        facts = ctx['reviewFacts']
        assert facts['total'] > 1 and facts['nextOffset'] == 1 and len(facts['nets']) == 1
        assert ctx['identity']['session'] == 'no_live_session'
        assert (await client.call_tool(tool.name, {'include_review': 'false'})).isError
        ev, copper = ctx['savedEvidence'], ctx['copperState']
        assert ev['physicalRecordCount'] == n and ctx['layerStack']['thicknessUnit'] == 'unknown', ev
        assert ev['missingPhysicalFields'] == ({'1': ['thickness'], '2': ['thickness']} if n == 2 else {})
        assert ev['missingRuleFields'] == (['TRACK/copperThickness1oz/0/stroMin'] if n == 2 else [])
        assert ev['missingResolvedIds'] == (['p1'] if n == 2 else [])
        assert ev['orphanResolvedIds'] == (['orphan'] if n == 2 else [])
        assert copper['pourDefinitionCount'] == copper['resolvedPourRecordCount'] == 2
        assert copper['filledPolygonCount'] == int(n == 4)
        assert ev['freshness'] == 'unknown' and not ev['nativeRebuildVerified']
        assert not ev['electricalConnectivityVerified']
        assert before == snapshot(folder)
        pcb = folder / 'pcb/Breathe.epcb2'
        pcb.write_bytes(pcb.read_bytes() + b'\n')
        stale = (await client.call_tool(tool.name, {'include_review': True})).structuredContent
        assert stale['status'] == 'stale' and not stale.get('reviewFacts')
    print(n, ev)


async def main():
    for n in (2, 4):
        with TemporaryDirectory() as tmp:
            await check(Path(tmp) / 'Breathe', n)


if __name__ == '__main__':
    asyncio.run(main())
