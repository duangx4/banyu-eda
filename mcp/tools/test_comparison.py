"""Read-only comparison: synthetic controls and an isolated stdio client."""
import asyncio
from copy import deepcopy
from math import isclose
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_snapshot import BASE, build, verify
from src.banyu.pcb.comparison import compare_candidates
from src.banyu.workspace.project import snapshot


def board():
    rows = []
    for ref, x, y, net in [('A',20,20,'V'), ('B',100,20,'V'), ('C',60,70,'M')]:
        common = dict(ref=ref, x=x, y=y, angle=0, layer=1, locked=False, grouped=False)
        rows.append(dict(kind='component', id=ref, bbox=[x-6,y-6,x+6,y+6],
                         outlinePaths=[['R',-6,6,12,12,0,0]], **common))
        rows.append(dict(kind='pad', id=ref+'1', parentId=ref, pin='1', net=net,
                         shape=dict(padType='ELLIPSE',width=10,height=10),
                         bbox=[x-5,y-5,x+5,y+5], **common))
    for key, a, z in [('a',[20,20],[20,50]), ('b',[20,50],[100,50]), ('c',[100,50],[100,20])]:
        rows.append(dict(kind='trace', id=key, layer=1, net='V', locked=False, start=a, end=z,
                         width=4, bbox=[min(a[0],z[0])-2,min(a[1],z[1])-2,max(a[0],z[0])+2,max(a[1],z[1])+2]))
    return dict(objects=rows, source_sha256='b'*64, pcbSha256='a'*64, copperLayers=[1,2],
                boardBounds=[0,0,5.08,5.08], nets=['V','M'])


def controls():
    data = board()
    original = deepcopy(data)
    line = dict(net='V', layer=1, width=4, points=[[20,20],[100,20]])
    route = dict(replace_trace_ids=['a','b','c'], lines=[line])
    shift = dict(ref='C', dx=0, dy=-20)
    joint = dict(label='joint', moves=[shift], routes=route)
    plan = dict(project_sha256='b'*64, pcb_sha256='a'*64, screen_mil=6,
                path_pairs=[dict(start='A.1',end='B.1'),dict(start='A.1',end='C.1'),dict(start='X.1',end='B.1')])
    def run(*items):
        return compare_candidates(data, dict(plan, candidates=list(items)))
    bad = dict(label='bad', routes=dict(route, lines=[dict(line,points=[[20,20],[99,20]])]))
    only = dict(label='move',moves=[shift])
    lost = dict(label='closer',moves=[dict(ref='A',dx=20,dy=0)])
    original_plan = deepcopy([joint,bad,only,lost])
    result = run(joint,bad,only,lost)
    assert not result['electricalConnectivityVerified'] and result['ruleCompliance']=='unknown'
    assert not {'score','rank','winner','recommended','selected'} & result.keys()
    assert result['savedPaths'][0]['planarLengthMil']==140
    j, rejected, moved, closer = result['candidates']
    assert rejected['status']=='unavailable' and 'paths' not in rejected
    assert j['positions'][0]['nearestForeignCopperMil']==(23.0,'C1','lines[0]:0')
    assert moved['positions'][0]['nearestForeignCopperMil']==(-7.0,'C1','b')
    assert j['routing']['replacement']['oldNearest']['gapMil']==13
    assert j['routing']['nearest']['gapMil']==23 and j['routing']['deltaPlanarMil']==-60
    assert j['routing']['replacement']['contactChanges']['counts']=={'retained':2}
    assert j['paths'][0]['deltaPlanarMil']==-60 and j['paths'][0]['deltaCenterMil']==0
    assert [p['reason'] for p in j['paths'][1:]]==['different_nets','pad_not_found']
    assert closer['paths'][0]['deltaCenterMil']==-20 and closer['paths'][0]['deltaPlanarMil'] is None
    assert closer['otherContactChanges']['counts']['lost']==1
    assert run(lost,only,bad,joint)['candidates']==result['candidates'][::-1]
    assert data==original and original_plan==[joint,bad,only,lost]
    print('PASS independent rows, replaced obstacle, planar delta, lost contact, unknown pairs, no mutation')

    cross = dict(line,net='M',points=[[60,10],[60,70]])
    def combined(layer):
        return dict(label=str(layer), routes=dict(route,lines=[line,dict(cross,layer=layer)]))
    through = dict(route, lines=[dict(line,points=[[20,20],[40,20]]),
                   dict(line,layer=2,points=[[40,20],[80,20]]),dict(line,points=[[80,20],[100,20]])],
                   through=[dict(net='V',at=[x,20],diameter=8,hole_diameter=4) for x in (40,80)])
    missing = deepcopy(through)
    del missing['through'][0]['hole_diameter']
    broken = deepcopy(through)
    broken['through'][0]['hole_diameter']=8
    outside = dict(label='outside', routes=dict(lines=[dict(line,points=[[1,10],[1,90]])]))
    a,b,v,u,no,edge = run(combined(1), combined(2), dict(label='via',routes=through),
                          dict(label='unknown',routes=missing),dict(label='drill',routes=broken),outside)['candidates']
    assert a['routing']['warningCount']==1 and a['routing']['nearest']['gapMil']==-4
    assert a['routing']['deltaPlanarMil']==0 and a['routing']['replacement']['planarDeltaMil']==-60
    assert b['routing']['warningCount']==0 and a['otherContactChanges']['counts']=={'added':1}
    extra = dict(line,net='M',points=[[10,105],[10,125]])
    distant = dict(line,net='T',points=[[10,105],[10,125]])
    data['nets'].append('T')
    mixed = run(dict(label='others',routes=dict(route,lines=[line,extra,distant])))['candidates'][0]['routing']
    assert mixed['nearest']['gapMil']==-4 and mixed['replacement']['newNearest']['gapMil']==43
    assert mixed['replacement']['deltaGapMil']==30
    data['nets'].pop()
    assert v['paths'][0]['deltaLayerChanges']==2 and v['paths'][0]['deltaPlanarMil']==-60
    assert u['routing']['missingDrill']==[0] and u['paths'][0]['deltaPlanarMil'] is None
    assert no['status']=='unavailable' and edge['routing']['outsideBoard']==['lines[0]']
    print('PASS proposal pairs, aggregate vs replaced length, layer isolation, through drill and board edge')

    for change in [dict(project_sha256='c'*64),dict(pcb_sha256='c'*64),dict(candidates=[joint,joint]),
                   dict(candidates=[]),dict(candidates=[joint]*7),dict(candidates=[dict(joint,score=1)]),
                   dict(screen_mil=float('nan')),dict(screen_mil=True),dict(candidates=[dict(joint,label=' ')])]:
        try:
            compare_candidates(data, {**plan, 'candidates':[joint], **change})
        except ValueError:
            continue
        raise AssertionError('invalid batch accepted')
    for key in ('locked','grouped'):
        for obj in (data['objects'][4],data['objects'][-1]):
            prior = obj.copy()
            obj[key]=True
            assert run(joint)['candidates'][0]['status']=='unavailable'
            obj.clear()
            obj.update(prior)
    data['objects'].append(dict(data['objects'][-1], id='branch',start=[20,50],end=[1,50]))
    assert 'branch' in run(joint)['candidates'][0]['message']
    data['objects'].pop()
    data['objects'][1].update(x=20,y=50)
    guarded = dict(joint,moves=[dict(ref='A',dx=0,dy=-30)])
    assert 'landing' in run(guarded)['candidates'][0]['message']
    print('PASS invalid batches, locked/grouped, branch and moved internal landing guards')


def holes():
    data = board()
    data['objects'].append(dict(kind='hole', id='C:q', parentId='C', ref='C', locked=False,
                                x=60,y=70,bbox=[57,67,63,73],layer=12,net=None,plated=False,
                                holeShape='round',holeDiameter=6))
    original = deepcopy(data)
    shift = dict(ref='C',dx=0,dy=-20)
    line = dict(net='V', layer=1, width=4, points=[[20,20],[100,20]])
    route = dict(replace_trace_ids=['a','b','c'], lines=[line])
    rows = [dict(label='shift',moves=[shift]),dict(label='joint',moves=[shift],routes=route),
            dict(label='new',routes=dict(lines=[dict(line,layer=2,points=[[40,70],[80,70]])]))]
    def run(items):
        return compare_candidates(data,dict(candidates=items,project_sha256='b'*64,pcb_sha256='a'*64,
                                            screen_mil=80,npth_track_mil=6))
    result=run(rows)
    assert result['savedNpthTrackScreen']['layers'][0]['nearest']['gapMil']==15
    shift, joint, new = [row['npthTrackScreen']['layers'] for row in result['candidates']]
    assert shift[0]['belowScreenCount']==1 and shift[0]['nearest']['traceId']=='b'
    assert joint[0]['belowScreenCount']==0 and joint[0]['nearest']['gapMil']==25
    assert new[0]['belowScreenCount']==0 and new[1]['nearest']['traceId']=='lines[0]:0'
    assert run(rows[::-1])['candidates']==result['candidates'][::-1] and data==original
    print('PASS NPTH projected and retained tracks, replacement exclusion, independent proposals')


async def sdk(root):
    runtime = root/'runtime'
    build(runtime)
    sample = root/'sample'
    shutil.copytree(BASE/'examples/synthetic/copies/baseline',sample)
    before = snapshot(sample)
    params = StdioServerParameters(command=sys.executable, args=['-I','-B','-X','utf8',
                                   str(runtime/'src/banyu/stdio.py'),'--workspace',str(root)],cwd=str(root))
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        hello = await client.initialize()
        assert '事实：' in hello.instructions and '下一步：' in hello.instructions
        tools = (await client.list_tools()).tools
        assert len(tools)==15 and all(t.annotations.readOnlyHint for t in tools)
        tool = next(t for t in tools if t.name=='banyu_pcb_context')
        assert 'comparison' in tool.inputSchema['properties'] and 'comparison' in tool.description
        assert 'npth_track_mil' in tool.inputSchema['properties'] and 'npthTrackScreen' in tool.description
        for stage in ('schematic', 'layout', 'routing', 'delivery', 'cli'):
            guide = await client.call_tool('banyu_design_guide',dict(stage=stage))
            data = guide.structuredContent
            checks = ''.join(data['checks'])
            assert not data['applied'] and not data['fabricationApproved']
            assert all(key in checks for key in ('事实：', '下一步：', '未复验', '版本变化'))
            if stage in ('layout', 'routing'):
                assert 'comparison' in checks and 'npthTrackScreen' in checks and '飞线端点' in checks
            if stage == 'routing':
                assert all(key in checks for key in ('coverage.corners', 'nearCorners', '盘外直角', '分支'))
        async def call(**args):
            reply = await client.call_tool(tool.name,args)
            assert not reply.isError, str(reply.content)[:220]
            return reply.structuredContent
        moves = [dict(ref='R1',dx=3,dy=0,rotation_deg=90)]
        rows = [dict(label='locked',moves=[dict(ref='J1',dx=1,dy=0)]),dict(label='rotate',moves=moves),
                dict(label='wire', routes=dict(lines=[dict(net='5V_IN',layer=1,width=4,points=[[80,80],[180,80]])]))]
        req = dict(project_sha256='a'*64,pcb_sha256='a'*64,candidates=rows,path_pairs=[dict(start='J1.1',end='R1.1')])
        assert (await call(comparison=req))['status']=='unbound'
        opened = (await client.call_tool('banyu_open_project',dict(project='sample'))).structuredContent
        assert (await call(comparison=req))['status']=='unavailable'
        req.update(project_sha256=opened['projectSha256'],pcb_sha256=opened['pcbSha256'])
        for bad in (True,'4',-1,1e7):
            for args in (dict(npth_track_mil=bad),dict(comparison=dict(req,npth_track_mil=bad))):
                assert (await client.call_tool(tool.name,args)).isError, args
        assert (await call(npth_track_mil=4,comparison=req))['status']=='unavailable'
        assert (await call(npth_track_mil=4))['npthTrackScreen']['screenMil']==4
        assert (await call(placement=dict(moves=moves),npth_track_mil=5))['placementPreview']['npthTrackScreen']['screenMil']==5
        req.update(npth_track_mil=7)
        for extra in [dict(placement=dict(moves=moves)),dict(limit=1),dict(region=[]),dict(include_review=True),
                      dict(path_pairs=req['path_pairs']),dict(include_svg=True)]:
            res = await call(comparison=req,**extra)
            assert res['status']=='unavailable' and 'comparison' not in res
        for args in [dict(comparison=req,approved=True),dict(comparison=dict(req,winner=1)),
                     dict(comparison=dict(req,candidates=[dict(rows[2],routes=dict(rows[2]['routes'],screen_mil=1))]))]:
            assert (await client.call_tool(tool.name,args)).isError
        res = await call(comparison=req)
        assert res['status']=='partial' and not res['applied'] and not res['fabricationApproved']
        assert all(res[k]==opened[k] for k in ['projectSha256','pcbSha256'])
        locked, rotated, wire = res['comparison']['candidates']
        assert wire['npthTrackScreen']['screenMil']==res['comparison']['savedNpthTrackScreen']['screenMil']==7
        assert locked['status']=='unavailable' and wire['routing']['addedPlanarMil']==100
        legacy = await call(placement=dict(moves=moves))
        assert rotated['positions'][0]['angleDeg']==legacy['placementPreview']['positions'][0]['angleDeg']
        assert (await call(comparison=req))==res and snapshot(sample)==before
        # Only invalidate the temporary synthetic copy, without touching the PCB.
        with next(sample.rglob('*.esch2')).open('ab') as f:
            f.write(b'\n')
        stale = await call(comparison=req)
        assert stale['status']=='stale' and 'comparison' not in stale
        print('PASS isolated SDK, 15 read-only tools, schema, guides, mixed args, legacy, stale sheet',verify(runtime))


if __name__=='__main__':
    controls()
    holes()
    with TemporaryDirectory() as temp:
        asyncio.run(sdk(Path(temp)))
