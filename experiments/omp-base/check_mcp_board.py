"""Public SDK example. Recreate a two-pad open circuit on a fresh copy of Breathe v1."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import mkdtemp

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / 'practice/555-breathing/native-checked/v1/Breathe'
WORKSPACE = ROOT / 'native-replay'


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob('*') if p.is_file()}


def make_fixture():
    """Omit only the two CTRL tracks from the public, fixed test input. Never edit the original."""
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    target = Path(mkdtemp(prefix='mcp-sample-', dir=WORKSPACE)) / 'BanyuDesign'
    for name in snapshot(EXAMPLE):
        src = EXAMPLE / name
        if src.suffix.lower() not in ('.epcb2', '.eprj3', '.esch2', '.ecfg'):
            continue
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == '.eprj3':
            data = json.loads(src.read_bytes())
            data['name'] = target.name
            (target / 'BanyuDesign.eprj3').write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
        elif src.suffix == '.epcb2':
            kept, skipped = [], []
            for row in src.read_bytes().splitlines(keepends=True):
                if b'"type":"LINE"' in row and b'"netName":"CTRL"' in row:
                    head, body = row.strip().split(b'||', 1)
                    info = json.loads(body.removesuffix(b'|'))
                    assert info['layerId'] == 1 and not info['locked']
                    skipped.append(json.loads(head)['id'])
                else:
                    kept.append(row)
            assert sorted(skipped) == ['ie331', 'ie332'], skipped
            dest.write_bytes(b''.join(kept))
        else:
            copyfile(src, dest)
    return target / 'BanyuDesign.eprj3'


@asynccontextmanager
async def session():
    params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py',
        '--workspace', 'native-replay'])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        yield client


async def call(client, name, **args):
    reply = await client.call_tool(name, args)
    assert not reply.isError and isinstance(reply.structuredContent, dict), name
    return reply.structuredContent


async def verify_copy(client, project, expected):
    before = snapshot(project.parent)
    opened = await call(client, 'banyu_open_project', project=str(project))
    assert opened['status'] == 'bound', opened
    result = await call(client, 'banyu_verify_board', source_sha256=opened['projectSha256'], confirm=True)
    assert result['status'] == expected and result['sourceUnchanged'], result
    assert result['verification']['reopened'] and result['verification']['reopenStatus'] == expected
    assert result['geometry']['changedNets'] == [] and not result['fabricationApproved']
    assert snapshot(project.parent) == before
    for row in result['rounds']:
        assert row['bomMatch'] and row['netlistMatch'] and row['erc'] == 0
        if expected == 'passed':
            assert row['strictDrc'] == 0 and len(row['groups']) == 8
    status = await call(client, 'banyu_project_status')
    assert status['project'] == str(project) and status['filesUnchanged']
    return result


async def open_fault(client):
    fixture = make_fixture()
    result = await verify_copy(client, fixture, 'failed')
    project = Path(result['project'])
    await call(client, 'banyu_open_project', project=str(project))
    report = await call(client, 'banyu_inspect_verification')
    assert report['status'] == 'failed' and len(report['samples']) == 2, report
    assert all(x['type'] == 'Connection Error' and x['net'] == 'CTRL' for x in report['samples'])
    return project, report


async def main(only_verify=False):
    before = snapshot(EXAMPLE)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    async with session() as client:
        project, report = await open_fault(client)
        print(json.dumps(dict(fault=project.parent.parent.name, samples=report['samples'])), flush=True)
        if not only_verify:
            source = snapshot(project.parent)
            a, b = report['samples']
            suggestion = await call(client, 'banyu_plan_route', net='CTRL', start=[a['x'], a['y']],
                                    end=[b['x'], b['y']], widthMm=.27)
            assert suggestion['status'] == 'planned' and suggestion['requiresNativeCheck'], suggestion
            repairs = suggestion['repairs']
            result = await call(client, 'banyu_resume_failed_board', source_run=project.parent.parent.name, repairs=repairs)
            assert result['status'] == 'passed' and result['verification']['reopenStatus'] == 'passed', result
            assert result['geometry']['changedNets'] == ['CTRL'] and snapshot(project.parent) == source
            verified = await verify_copy(client, Path(result['project']), 'passed')
            print(json.dumps(dict(repaired=Path(result['project']).parent.parent.name,
                                  verified=Path(verified['project']).parent.parent.name,
                                  checks=verified['rounds'], sourceUnchanged=True)))
    assert snapshot(EXAMPLE) == before


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only-verify', action='store_true')
    asyncio.run(main(parser.parse_args().only_verify))
