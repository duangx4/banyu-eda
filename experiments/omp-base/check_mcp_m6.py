"""M6: one native build, one independent existing-board check. No online model."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import mkdtemp
import tomllib
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_mcp_workspace import ROOT, call, session, snapshot


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')


def check(result):
    assert result['status'] == 'passed', str(result)[:1400]
    assert result['verification']['reopened'] and not result['fabricationApproved']
    assert [r['phase'] for r in result['rounds']] == ['verify', 'reopen']
    for row in result['rounds']:
        assert row['bomMatch'] and row['netlistMatch'] and row['erc'] == row['strictDrc'] == 0
        assert len(row['groups']) == 8 and not any(row['groups'].values())
    with ZipFile(result['archive']) as z:
        manifest = json.loads(z.read('review.json'))
        assert set(z.namelist()) == set(manifest['files']) | {'review.json'}
        assert manifest['projectSha256'] == result['projectSha256']
        assert all(sha256(z.read(p)).hexdigest() == value for p, value in manifest['files'].items())
    print(result['version'], result['status'], result['rounds'][-1], flush=True)


async def build(client, workspace):
    assert (await call(client))['workspaceState'] == 'empty'
    design = tomllib.loads((ROOT/'cases/boardkit/indicator.toml').read_text('utf8'))
    args = dict(requirement='5 V 和 3.3 V 双路指示灯，32 × 20 mm，交付可编辑工程与 BOM',
                design=design, version='Rail-A')
    preview = await call(client, 'preview_board', **args)
    assert preview['status'] == 'preview' and preview['parts'] == 7, preview
    gate = await call(client, 'create_board', plan_id=preview['planId'])
    assert gate['status'] == 'requires_confirmation' and not list(workspace.iterdir())
    result = await call(client, 'create_board', plan_id=preview['planId'], confirm=True)
    save(workspace/'new-result.json', result)
    check(result)
    assert result['designMatched']
    assert (await call(client, 'create_board', plan_id=preview['planId'], confirm=True))['status'] == 'requires_preview'
    assert (await call(client, 'preview_board', **args))['status'] == 'unavailable'
    await call(client, 'open_project', project=result['project'])
    status = await call(client, 'project_overview')
    assert status['reportStatus'] == 'passed' and status['components'] == 7
    assert status['projectSha256'] == result['projectSha256']
    assert (await call(client, 'pin', ref='P7', pin='1'))['nets'] == ['AUX']


async def existing(client, workspace, source):
    # Both the archived Banyu555 and public Breathe example have this control connection.
    assert source.is_dir() and not workspace.is_relative_to(source)
    assert not any(p.is_symlink() or p.is_junction() for p in source.rglob('*'))
    before = snapshot(source)
    base = workspace/'input'/source.name
    copytree(source, base)
    saved = source.parent/'sch.json'
    if not saved.is_file():
        saved = source.parent/'netlist.json'
    sch = json.loads(saved.read_text('utf-8-sig'))['components']
    ctrl = sorted(f"{item['props']['Designator']}.{pin}" for item in sch.values()
                  for pin, obj in item['pinInfoMap'].items() if obj['net'] == 'CTRL')
    assert ctrl == ['C4.1', 'U2.5']
    listed = await call(client, intent='check')
    project, = base.glob('*.eprj3')
    assert str(project) in {p['project'] for p in listed['projects']}
    opened = await call(client, 'open_project', project=str(project))
    assert opened['status'] == 'bound', opened
    assert (await call(client, 'open_project', project=str(source)))['status'] == 'unavailable'
    state = await call(client, 'project_overview')
    assert state['projectSha256'] == opened['projectSha256'] and state['status'] == 'available'
    pins = await call(client, 'pin', ref='U2', pin='5')
    net = await call(client, 'net', net='CTRL')
    assert pins['nets'] == ['CTRL'] and pins['peers'] == ['C4.1'] and sorted(net['pads']) == ctrl
    assert (await call(client, 'inspect_verification'))['status'] == 'unavailable'
    version = '555-review'
    gate = await call(client, 'verify_board', version=version)
    assert gate['status'] == 'requires_confirmation' and not Path(gate['destination']).exists()
    stale = await call(client, 'verify_board', confirm=True, version=version, source_sha256='0'*64)
    assert stale['status'] == 'stale' and not Path(gate['destination']).exists()
    result = await call(client, 'verify_board', source_sha256=opened['projectSha256'], version=version, confirm=True)
    save(workspace/'existing-result.json', result)
    assert snapshot(source) == snapshot(base) == before and result['sourceUnchanged']
    check(result)
    assert result['geometry']['changedNets'] == [] and result['sourceProjectSha256'] == state['projectSha256']
    assert (await call(client, 'project_status'))['project'] == str(project)
    assert (await call(client, 'open_project', project=result['project']))['status'] == 'bound'
    assert (await call(client, 'inspect_verification'))['status'] == 'passed'
    save(workspace/'handoff.json', dict(project=opened, files=before, sourceUnchanged=True,
                                      pad=pins, net=net, independentSch=ctrl, copy=result['project']))


async def reference_check(client, workspace):
    """Exercise citation checks in the empty test workspace without invoking the CLI."""
    doc = workspace/'requirements.csv'
    doc.write_text('板框,32 × 20 mm\n输入电压,5 V\n', encoding='utf8')
    names = await call(client, intent='references')
    assert doc.name in names['referencePaths']
    read = await call(client, 'read_reference', path=doc.name)
    assert read['pendingLines'] == [1, 2] and read['entries'][0]['constraint']['value'] == [32, 20]
    assert (await call(client, 'read_reference', path='../other.csv'))['status'] == 'unavailable'
    citations = [dict(path=doc.name, sha256=read['sha256'], page=1, line=i, confirmed=True) for i in [1, 2]]
    design = tomllib.loads((ROOT/'cases/boardkit/indicator.toml').read_text('utf8'))
    args = dict(requirement='按已确认资料设计双路指示灯', version='Cited', references=citations)
    bad = await call(client, 'preview_board', design=dict(design, size=[33, 20]), **args)
    assert bad['status'] == 'unavailable' and 'sizeMm' in bad['message']
    preview = await call(client, 'preview_board', design=design, **args)
    assert preview['status'] == 'preview' and len(preview['references']) == 2
    doc.write_text('板框,40 × 28 mm', encoding='utf8')
    stale = await call(client, 'create_board', plan_id=preview['planId'], confirm=True)
    assert stale['status'] == 'unavailable' and not Path(preview['destination']).exists()
    print('Reference citations, conflicts, changed input and boundary: OK')


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', choices=('build', 'existing', 'references'))
    parser.add_argument('--source', type=Path, default=ROOT/'practice/555-breathing/native-checked/v1/Breathe')
    parser.add_argument('--output-parent', type=Path, default=ROOT/'native-replay')
    args = parser.parse_args()
    parent = args.output_parent.resolve()
    parent.mkdir(exist_ok=True)
    workspace = Path(mkdtemp(prefix='m6-', dir=parent)).resolve()
    print(workspace, flush=True)
    async with session(workspace) as client:
        if args.only in (None, 'build'):
            await build(client, workspace)
        if args.only in (None, 'existing'):
            await existing(client, workspace, args.source.resolve())
        if args.only in (None, 'references'):
            await reference_check(client, workspace)


if __name__ == '__main__':
    asyncio.run(main())
