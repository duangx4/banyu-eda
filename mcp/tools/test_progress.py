"""M16 saved-review feedback: public fixtures and isolated stdio."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / 'tools'))
from runtime_snapshot import build, verify
from src.banyu.reader import Reader
from src.banyu.review.progress import Findings, _changes
from src.banyu.verification.reports import DRC_GROUPS, EVIDENCE
from src.banyu.workspace.project import snapshot


def stream(reader):
    a = dict(code='right_angle', level='style', net='V', layer=1, traceIds=['a', 'b'])
    b = dict(a, level='unknown', traceIds=['c', 'd'])
    c = dict(code='via_drill_on_smd', level='process_review', viaId='v', pad={'ref':'C1','padId':'1'})
    with (patch('src.banyu.review.geometry._overlaps', side_effect=lambda *_: iter([c])),
          patch('src.banyu.review.geometry._corners', side_effect=lambda *_: iter([a, b]))):
        first = reader.design_review(limit=1)
        last = reader.design_review(offset=2, limit=1, history=['not-read'])
        assert first['findings'] != last['findings'] and first['progress'] == last['progress']
        p = first['progress']
        assert p['geometry']['byLevel'] == dict(style=1, unknown=1, process_review=1)
        assert p['suggestions']['count'] == 1 and p['mustFix']['count'] == 1
        assert '盘外拐角' in p['geometry']['examples'][-1]['recheck']
        assert p['comparison']['status'] == 'not_requested'
    def keys(*rows):
        result = Findings(compare=True)
        for row in rows:
            result.add(row)
        return result.keys
    assert keys(a) == keys(dict(a, traceIds=['b','a']))
    assert keys(a) != keys(dict(a, level='unknown'))
    delta = _changes([('old', keys(a)), ('new', keys(dict(a, traceIds=['a','c'])))])
    assert delta['status'] == 'mixed' and delta['stillDetected']['total'] == 0
    assert delta['newlyDetected']['total'] == delta['noLongerDetected']['total'] == 1
    assert not _changes([(x, keys(b,c)) for x in '123'])['changeStrategy']
    assert not _changes([(x, keys(a)) for x in '121'])['changeStrategy']
    print('PASS whole-stream buckets, reordered endpoints, replaced objects, missing evidence and cycles')


def verification(reader):
    plan = reader.bound.plan
    folder = reader.bound.project.parent
    def write(name, payload):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding='utf8')
    def review():
        return reader.design_review()['progress']
    detail = dict(state='passed', totalCount=0, checkedAt=1, violations=[], failedItems=0,
                  groups=[dict(name=g, count=0) for g in sorted(DRC_GROUPS)])
    data = dict(erc=[], errors=[], detailed=detail, projectSha256=plan['projectSha256'], pcbSha256=plan['pcbSha256'])
    assert review()['verification']['status'] == 'unavailable'
    write('verify.json', dict(data, projectSha256='0'*64))
    stale = review()
    assert stale['verification']['status'] == 'stale' and 'drcTotal' not in stale['verification']
    write('verify.json', dict(data, erc=[{'name':'example'}]))
    failed = review()
    assert failed['verification']['ercCount'] == 1 and failed['mustFix']['count'] == 2
    assert failed['execution'] == 'completed' and '飞线另查' in failed['nextAction']
    write('verify.json', data)
    assert review()['verification']['status'] == 'unverified'
    for name in EVIDENCE:
        write(name, data if name in ('verify.json', 'reopened/reopen.json') else {})
    rounds = [dict(phase=phase, passed=True, bomMatch=True, netlistMatch=True, components=1, pads=1,
                   logicalPins=1, bom=1, erc=0, strictDrc=0, groups=dict.fromkeys(DRC_GROUPS, 0))
              for phase in ('verify','reopen')]
    write('run.json', dict(schema='banyu.verify.v1', reopened=True, sourceUnchanged=True, passed=True,
          rounds=rounds, projectSha256=plan['projectSha256'], pcbSha256=plan['pcbSha256'],
          evidence={name:sha256((folder/name).read_bytes()).hexdigest() for name in EVIDENCE}))
    ok = review()
    assert ok['verification']['status'] == 'passed' and ok['passed']['count'] == 1
    assert ok['mustFix']['count'] == 1 and ok['suggestions']['count'] == 1
    write('reopened/reopen.json', {})
    assert review()['verification']['status'] == 'stale'
    print('PASS synthetic native evidence: missing, mismatched, failed, single round, reopened, tampered')


def local(root):
    for name in ('baseline','wrong-5v','widen-5v'):
        shutil.copytree(BASE / 'examples/synthetic/copies' / name, root / name)
    reader = Reader(root)
    assert reader.design_review()['status'] == 'unbound'
    assert reader.open_project('baseline')['status'] == 'bound'
    current = reader.bound.project
    page = next(current.parent.rglob('*.esch2')).relative_to(root).as_posix()
    sheet = reader.design_review(sheet=page)
    assert sheet['progress']['mustFix']['count'] == 1 and 'verification' not in sheet['progress']
    assert '无独立功能框' in sheet['progress']['summary']
    with patch.dict(next(iter(reader.bound.inventory['parts'].values())), layer=2):
        bottom = reader.design_review()
        assert bottom['status'] == 'partial' and bottom['sheetReview']['layoutBlocked']
        assert bottom['progress']['mustFix']['count'] == 1
    assert reader.design_review(sheet=page, history=['wrong-5v'])['status'] == 'unavailable'
    stream(reader)
    for history in (['../baseline'], [str(current.parent)], ['missing'], [], ['baseline']*3):
        review = reader.design_review(history=history)
        assert review['status'] == 'available' and review['progress']['comparison']['status'] == 'unavailable'
        assert reader.bound.project == current
    def compare(history):
        return reader.design_review(history=history)['progress']['comparison']
    assert compare(['baseline'])['status'] == 'same_version'
    assert not compare(['wrong-5v','wrong-5v'])['changeStrategy']
    assert compare(['wrong-5v','widen-5v'])['changeStrategy']
    from src.banyu.workspace import project as work
    old = root / 'wrong-5v'
    original = work.observation_snapshot
    def changed(path, **kwargs):
        result = original(path, **kwargs)
        if path.parent == old:
            target = old / result[0]['pcb']
            target.write_bytes(target.read_bytes() + b'\n')
        return result
    with patch.object(work, 'observation_snapshot', changed):
        assert compare(['wrong-5v'])['status'] == 'unavailable'
    multi = root / 'multi'
    shutil.copytree(current.parent, multi)
    project = multi / current.name
    doc = json.loads(project.read_bytes())
    ident, entry = next(iter(doc['profile']['sheets'].items()))
    second = ident + '-second'
    sheet_file = next(multi.rglob('*.esch2'))
    sheet_file.with_name('Two.esch2').write_bytes(sheet_file.read_bytes().replace(ident.encode(), second.encode()))
    doc['profile']['sheets'][second] = dict(entry, uuid=second, title='Two')
    project.write_text(json.dumps(doc), encoding='utf8')
    assert compare(['multi'])['status'] == 'unavailable'
    assert reader.open_project('multi')['status'] == 'bound'
    multi_result = reader.design_review(reference='unused')
    assert multi_result['status'] == 'partial' and multi_result['progress']['mustFix']['count'] == 2
    assert multi_result['progress']['needsReview']['count'] == 2
    assert reader.open_project('baseline')['status'] == 'bound'
    verification(reader)
    current.write_bytes(current.read_bytes() + b'\n')
    assert reader.design_review(history=['multi'])['status'] == 'stale'
    print('PASS sheet-only, multi-sheet, stale history, stale current, bounded paths and explicit distinct versions')


async def sdk(runtime, root):
    params = StdioServerParameters(command=sys.executable, args=['-I','-B','-X','utf8',
                                   str(runtime/'src/banyu/stdio.py'),'--workspace',str(root)], cwd=str(root))
    before = snapshot(root)
    with TemporaryFile(mode='w+',encoding='utf8') as log:
        async with stdio_client(params,errlog=log) as streams, ClientSession(*streams) as client:
            hello = await client.initialize()
            assert 'progress' in hello.instructions and 'history' in hello.instructions
            tools = (await client.list_tools()).tools
            assert len(tools) == 15 and all(t.annotations.readOnlyHint for t in tools)
            tool = next(t for t in tools if t.name == 'banyu_design_review')
            assert 'history' in tool.inputSchema['properties'] and 'progress' in tool.description
            for stage in ('schematic','layout','routing','delivery','cli'):
                guide = await client.call_tool('banyu_design_guide', dict(stage=stage))
                text = ''.join(guide.structuredContent['checks'])
                assert all(t in text for t in ('history', 'progress', '必须修复', '建议优化', '换方案'))
            async def call(**kw):
                reply = await client.call_tool(tool.name, kw)
                assert not reply.isError
                result = reply.structuredContent
                assert not result['applied'] and not result['fabricationApproved']
                return result
            for kw in (dict(history=[]),dict(history=['x']*3),dict(passed=True)):
                assert (await client.call_tool(tool.name,kw)).isError
            opened = await client.call_tool('banyu_open_project', dict(project='widen-5v'))
            assert opened.structuredContent['status'] == 'bound'
            p = (await call(history=['baseline']))['progress']
            assert p['comparison']['status'] == 'unchanged' and not p['comparison']['changeStrategy']
            assert (await call(history=['baseline']))['progress'] == p
    assert snapshot(root) == before
    verify(runtime)
    print('PASS isolated stdio, strict schema, five guides, read-only inventory')


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        local(root / 'samples')
        runtime = root / 'runtime'
        build(runtime)
        asyncio.run(sdk(runtime, root / 'samples'))
