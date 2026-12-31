"""M16 read-only regression: synthetic corners, optional known two-sided projects."""
import asyncio
import base64
import json
import math
import sys
from hashlib import sha256
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from shapely.geometry import Point

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from src.banyu.easyeda.board import board_outline, outline
from src.banyu.pcb.placement import preview, project_board
from src.banyu.pcb.extract import extract
from src.banyu.pcb.coordination import route_preview
from src.banyu.review.geometry import screen, _curves, _arc_hint, _line_ends
from src.banyu.easyeda.board import Layout
from src.banyu.core.values import MIL_MM
from shapely.affinity import rotate, translate
from shapely.geometry import box
from src.banyu.workspace.project import snapshot


def corners():
    raw = ['R', 0, 100, 200, 100, 0, 20]
    edge = board_outline(raw)
    assert edge.is_valid and not edge.covers(Point(.01, -.01))
    assert abs(edge.area - (20000 - (4 - math.pi) * 400) * .0254**2) < .001
    for x, y in [(1, 1), (199, 1), (199, 99), (1, 99)]:
        assert not edge.covers(Point(x * .0254, -y * .0254))
    square = [*raw[:6], 0]
    assert board_outline(square).equals(outline(square))
    for args in [(100, 100, 50), (100, 200, 50), (200, 100, 50)]:
        w, h, radius = args
        assert board_outline(['R', -50, 20, w, h, 0, radius]).is_valid
    for bad in [[*raw[:6], v] for v in (-1, 51, True, None, math.inf, math.nan)] + [raw[:-1], [*raw[:5], 45, 20]]:
        try:
            board_outline(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    try:
        outline(raw)
    except ValueError:
        pass
    else:
        raise AssertionError('unexpected rounded pad acceptance')
    common = dict(ref='X', locked=False, grouped=False, layer=1, x=2, y=2, bbox=[1, 1, 3, 3])
    data = dict(objects=[dict(kind='outline', paths=[raw], id='frame'),
                         dict(kind='component', id='part', **common),
                         dict(kind='pad', id='pin', parentId='part', **common)])
    assert not preview(data, 'X', 0, 0, [])['boardBoxContains']
    assert preview(data, 'X', 30, 30, [])['boardBoxContains']
    print('PASS geometry: four cut corners, area, square, limiting radii, rejection, placement')


def rotations():
    common = dict(ref='X', locked=False, grouped=False, layer=2, x=20, y=20, angle=0)
    part = dict(kind='component', id='part', outlinePaths=[[-5,-1,'L',5,-1,5,3,-5,3,-5,-1]],
                bbox=[15,17,25,21], **common)
    pad = dict(kind='pad', id='pad', parentId='part', pin='1', net='N', bbox=[15,19,25,21],
               shape=dict(padType='RECT',width=10,height=2), **common)
    def trace(key,x,y):
        return dict(kind='trace',id=key,net='N',layer=2,locked=False,start=[x,y],end=[x+.2,y],width=1,bbox=[x-.5,y-.5,x+.7,y+.5])
    data = dict(boardBounds=[0,0,3,3],objects=[part,pad,trace('a',24,20),trace('b',20,24)],
                pcbSha256='a'*64,copperLayers=[1,2],nets=['N'])
    def run(deg):
        return project_board(data,dict(moves=[dict(ref='X',dx=0,dy=0,rotation_deg=deg)]))
    moved, report = run(90)
    assert moved['objects'][0]['bbox']==[19,15,23,25]
    assert moved['objects'][1]['bbox']==[19,15,21,25]
    assert [(v['objectId'],v['change']) for v in report['contactChanges']]==[('a','lost'),('b','added')]
    assert part['angle']==0 and run(0)[1]['method']=='simultaneous_translation'
    proposal=dict(pcb_sha256=data['pcbSha256'],replace_trace_ids=['a'],
                  lines=[dict(net='N',layer=2,width=1,points=[[24,20],[24.2,20]])])
    joint=route_preview(moved,proposal,original=data)['replacement']['contactChanges']
    assert [(v['objectId'],v['change']) for v in joint]==[('pad','lost')]
    other = dict(part, id='other', ref='Y', x=17, y=23, bbox=[16,22,18,24],
                 outlinePaths=[['R',-1,1,2,2,0,0]])
    foreign = dict(pad,id='foreign',parentId='other',ref='Y',x=17,y=23,net='M',
                   bbox=other['bbox'],shape=dict(padType='RECT',width=2,height=2))
    data['objects'].extend([other,foreign])
    data['nets'].append('M')
    diagonal, detail = run(45)
    pos = detail['positions'][0]
    expected = 2*math.sqrt(2)-1
    assert math.isclose(pos['nearestForeignCopperMil'][0],expected)
    assert math.isclose(pos['nearestBodyMil'][0],expected)
    assert pos['nearestBodyBasis']=='outline' and pos['nearestForeignCopperBasis']=='nominal'
    route = dict(pcb_sha256=data['pcbSha256'],lines=[dict(net='M',layer=2,width=1,points=[[17,23],[16,24]])])
    assert route_preview(diagonal,route)['candidates'][0]['nearestSaved']['second']=='b'
    isolated = dict(diagonal,objects=[o for o in diagonal['objects'] if o['kind']!='trace'])
    near = route_preview(isolated,route)['candidates'][0]['nearestSaved']
    assert near['second']=='pad' and not near['padBoxLowerBound']
    assert math.isclose(near['gapMil'],3*math.sqrt(2)-1.5)
    other.pop('outlinePaths')
    foreign['shape']={}
    fallback = run(45)[1]['positions'][0]
    assert fallback['nearestBodyBasis']==fallback['nearestForeignCopperBasis']=='outer_bound'
    foreign.update(net='N',x=24,y=20,bbox=[23,19,25,21],shape=dict(padType='RECT',width=2,height=2))
    assert run(90)[1]['contactChanges'][-1]['change']=='lost'
    _, trial = project_board(data,dict(moves=[dict(ref='X',dx=-2,dy=0),dict(ref='Y',dx=1,dy=0)],
                                    links=[dict(ref='X',pin='1',other='Y',other_pin='1')]))
    link = trial['positions'][0]['links'][0]
    assert (link['savedStraightMil'],link['straightMil'],link['deltaStraightMil'])==(4,7,3)
    foreign.update(x=26,bbox=[25,19,27,21])
    assert run(90)[1]['contactChanges'][-1]['change']=='unknown'
    del data['objects'][-2:]
    pad['angle']=45
    assert run(45)[0]['objects'][1]['bbox']==[15,19,25,21]
    for target,key,value in [(part,'outlinePaths',[]),(pad,'locked',True),(pad,'shape',{}),(part,'grouped',True)]:
        old=target[key]
        target[key]=value
        try:
            run(45)
        except ValueError:
            pass
        else:
            raise AssertionError(key)
        finally:
            target[key]=old
    print('PASS rotation: asymmetric bottom outline, mirrored local angle, lost/added, incomplete and protected')


def tangents():
    arc=dict(layerId=3,path=[1,0,'ARC',90,0,1])
    lines={('POLY','a'):dict(layerId=3,path=[1,-2,'L',1,0]),
           ('POLY','b'):dict(layerId=3,path=[0,1,'L',-2,1])}
    assert _arc_hint(arc,_line_ends(lines))=='asSaved'
    arc['path'][3]=-90
    assert _arc_hint(arc,_line_ends(lines))=='reversed'
    lines['POLY','b']['path']=[0,1,'L',0,2]
    assert _arc_hint(arc,_line_ends(lines))=='conflict'
    lines['POLY','b']['layerId']=4
    lines['POLY','duplicate']=lines['POLY','a']
    assert _arc_hint(arc,_line_ends(lines))=='unknown'
    print('PASS tangent hints: saved, reversed, conflict, branch and layer isolation')


def sides():
    board = Layout.__new__(Layout)
    board.parts = {}
    board.footprints = {}
    board.nets = {}
    board.pcb = {}
    for ref,layer in [('A',1),('B',2),('S',2)]:
        board.parts[ref]=dict(id=ref,layer=layer,footprint=ref,angle=0,xMm=0,yMm=0)
        board.footprints[ref]={}
        if ref!='S':
            board.footprints[ref]['PAD','p']=dict(num='1',layerId=1,centerX=0,
                centerY=20 if layer==1 else -20,padAngle=0,
                defaultPad=dict(padType='RECT',width=10,height=10,radius=100))
            board.nets[ref,'p']=('1','N')
    stroke=dict(layerId=3,width=1,path=[-2,-20,'L',2,-20])
    board.footprints['S']['POLY','s']=stroke
    via=dict(viaType='NORMAL',centerX=0,centerY=20,holeDiameter=1,netName='N')
    board.pcb['VIA','v']=via
    def hits():
        return [(r['code'],r['pad']['layer']) for r in screen(board)['findings']]
    assert hits()==[('via_drill_on_smd',1),('via_drill_on_smd',2),('footprint_silk_on_smd',2)]
    board.footprints['B']['POLY','local']=dict(stroke)
    assert ('own_silk_on_smd',2) in hits()
    board.footprints['B']['POLY','local']['layerId']=4
    assert ('own_silk_on_smd',2) not in hits()
    del board.footprints['B']['POLY','local']
    stroke['layerId']=4
    assert hits()[-1]==('footprint_silk_on_smd',1) and len(hits())==3
    via.update(centerX=4.8,centerY=24.8)
    stroke['path']=[4.6,-24.8,'L',4.9,-24.8]
    assert not hits()
    board.parts['S'].update(angle=90,xMm=20*MIL_MM,yMm=-20*MIL_MM)
    stroke.update(layerId=3,path=[-2,-20,'L',2,-20])
    assert hits()==[('footprint_silk_on_smd',2)]
    via.update(viaType='BLIND',centerX=0,centerY=20)
    assert screen(board)['coverage']['skippedVias']==1 and len(hits())==1
    board.footprints['S']['POLY','arc']=dict(layerId=3,path=[0,0,'ARC',0,1,1],width=1)
    assert screen(board)['coverage']['skippedSilkByType']=={'arc':1}
    board.parts['S'].update(angle=0,xMm=0,yMm=0)
    stroke['path']=[-10,-10,'ARC',180,10,-10]
    assert hits()==[('silk_arc_direction_unknown',2)]
    hit=screen(board)['findings'][0]
    assert hit['silkRef']=='S' and hit['arcHints']=={'s':'unknown'}
    stroke['path']=['CIRCLE',0,-20,10]
    assert not hits() and screen(board)['coverage']['checkedSilkCircles']==1
    stroke['path']=['CIRCLE',0,-10,10]
    assert hits()==[('footprint_silk_on_smd',2)]
    stroke['path']=[0,-20,'ARC',-90,10,-10]
    assert hits()==[('footprint_silk_on_smd',2)]
    stroke['path']=[10,0,'ARC',270,0,-10]
    curves=_curves(stroke,board.parts['S'])
    assert len(curves)==2 and curves[0].covers(Point(-10*MIL_MM,0))
    for path in (['CIRCLE',0,0,-1],[1,1,'ARC',360,2,2],[1,1,'ARC',45,1,1],[0,0,'ARC',90,math.inf,1]):
        assert not _curves(dict(path=path,width=1),board.parts['S'])
    del board.footprints['S']['POLY','s']
    fill=dict(layerId=3,fillStyle='SOLID',width=2,path=[['R',-1,-19,2,2,0,0]])
    board.footprints['S']['FILL','f']=fill
    assert hits()==[('footprint_silk_on_smd',2)]
    fill['path']=[['R',5.5,-19,2,2,0,0]]
    assert hits()==[('silk_fill_border_unknown',2)]
    fill['path']*=2
    assert not hits() and screen(board)['coverage']['skippedSilkByType']['FILL']==1
    for i,flags in enumerate([(False,False),(False,True),(None,False),(0,0)]):
        row=dict(layerId=3,keyVisible=flags[0],valueVisible=flags[1])
        board.pcb['ATTR',str(i)]=board.footprints['S']['ATTR',str(i)]=row
    cov=screen(board)['coverage']
    assert cov['boardSilkAttrs']==dict(hidden=1,visible=1,unknown=2)
    assert cov['hiddenFootprintAttrs']==1 and cov['skippedSilkByType']['ATTR']==3
    assert cov['boardTextAnchors']==dict(top=0,bottom=0,skipped=1)
    for row in board.pcb.values():
        if 'keyVisible' in row:
            row.update(x=0,y=20)
    board.pcb['STRING','bottom']=dict(layerId=4,x=0,y=20,text='X')
    board.pcb['STRING','bad']=dict(layerId=4,x=True,y=20,text='Y')
    board.pcb['STRING','outside']=dict(layerId=3,x=0,y=-20,text='Z')
    assert hits()==[('board_text_anchor_on_smd',1),('board_text_anchor_on_smd',2)]
    page=screen(board,offset=1,limit=1)
    assert page['coverage']['boardTextAnchors']==dict(top=2,bottom=1,skipped=1)
    assert page['findings'][0]['glyphOverlap']=='unverified' and page['nextOffset'] is None
    print('PASS sides, curves, fills, visibility, vias')
    board.pcb.clear()
    label=dict(layerId=3,text='MMMM',x=-12,y=20,fontSize=10,origin='LEFT_MIDDLE')
    board.pcb['STRING','first']=label
    board.pcb['STRING','second']=dict(label)
    board.pcb['STRING','back']=dict(label,layerId=4,y=100)
    report=screen(board)
    assert report['counts']['text_on_text_candidate']==1
    assert report['counts']['text_on_smd_candidate']==2
    assert 'board_text_anchor_on_smd' not in report['counts']
    board.pcb['STRING','second']['layerId']=4
    assert 'text_on_text_candidate' not in screen(board)['counts']
    print('PASS glyph masks: off-anchor strokes, text pairs, opposite sides')


async def replay(root, names):
    params = StdioServerParameters(command=sys.executable, args=['-I', '-B', '-X', 'utf8',
        str(BASE/'src/banyu/stdio.py'), '--workspace', str(root)])
    async with stdio_client(params) as streams, ClientSession(*streams) as c:
        await c.initialize()
        tools = (await c.list_tools()).tools
        assert len(tools) == 15 and all(t.annotations.readOnlyHint for t in tools)
        async def call(tool, **args):
            res = await c.call_tool('banyu_' + tool, args)
            assert not res.isError, str(res.content[0])[:160]
            j = res.structuredContent
            if tool == 'pcb_preview':
                png = base64.b64decode(res.content[1].data, validate=True)
                assert sha256(png).hexdigest() == j['imageSha256'] and j['side'] == args['side']
                assert j['fabricationApproved'] is False and j['applied'] is False
            return j
        for stage, key in [('layout','朝向'), ('routing','getRatlines'), ('cli','rotation')]:
            guide = await call('design_guide', stage=stage)
            assert key in str(guide)
        print('PASS stdio: 15 read-only tools and layout / routing / cli guidance')
        assert (await call('design_review', shield_stitching=False))['status']=='unbound'
        for name in names:
            project = root/name
            before = snapshot(project)
            bound = await call('open_project', project=name)
            assert bound['status']=='bound', bound.get('message')
            rows=extract(next(project.glob('*.eprj3')))['objects']
            for layer in (1,2):
                part=max((o for o in rows if o['kind']=='component' and o['layer']==layer and o['bbox']
                          and not o['locked'] and not o['grouped'] and o['angle']%90==0),
                         key=lambda o:sum(p.get('parentId')==o['id'] for p in rows))
                origin=(part['x'], part['y'])
                move=dict(ref=part['ref'],dx=7,dy=-3,rotation_deg=37)
                res=await call('pcb_context',placement=dict(moves=[move]))
                assert res['status']=='available' and res['applied'] is False, res.get('message')
                pos=res['placementPreview']['positions'][0]
                def transform(g):
                    return translate(rotate(g,37,origin=origin),7,-3)
                def close(actual,expected):
                    assert all(abs(a-b)<1e-6 for a,b in zip(actual,expected,strict=True))
                close(pos['bbox'],transform(box(*part['bbox'])).bounds)
                pads={o['id']:o for o in rows if o.get('parentId')==part['id'] and o['kind']=='pad'}
                assert len(pos['pads'])==len(pads)>0
                for p in pos['pads']:
                    old=pads[p['id']]
                    close((p['x'],p['y']),transform(Point(old['x'],old['y'])).coords[0])
                    shape=old['shape']
                    assert (part['angle']+old['angle'])%90==0
                    radius=min(shape['width'],shape['height'])/2*(1 if shape['padType']=='OVAL' else shape.get('radius',0)/100)
                    left,bottom,right,top=old['bbox']
                    inner=transform(box(left+radius,bottom+radius,right-radius,top-radius)).bounds
                    close(p['bbox'],[v+s*radius for v,s in zip(inner,(-1,-1,1,1))])
                print('PASS',name,'layer',layer,'37 degrees',len(pads),'pads')
            context = await call('pcb_context', limit=2)
            assert context['status']=='available' and context['pcbSha256']==bound['pcbSha256'], context.get('message')
            for side in ('top', 'bottom'):
                image = await call('pcb_preview', side=side, pixels=960)
                assert image['pcbSha256'] == bound['pcbSha256']
            review = await call('design_review')
            assert review['status']=='partial' and review['pcbReview']=='geometry_only',review.get('message')
            assert not any('原理图图面' in item for item in review['unchecked'])
            assert review['pcbSha256']==bound['pcbSha256'] and min(review['coverage']['smdBySide'].values())>0
            page=await call('design_review',limit=1,offset=1)
            assert page['findings']==review['findings'][1:2] and page['total']==review['total']
            print('geometry',review['coverage'],review['counts'])
            cov=review['coverage']
            assert sum(cov['arcTangentHints'].values())==cov['screenedSilkArcs']
            for hit in review['findings']:
                if hit['code']=='silk_arc_direction_unknown':
                    assert set(hit['arcHints'])==set(hit['silkIds'])
                    assert hit['level']=='unknown'
            assert sum(cov['skippedSilkByType'].values())==cov['skippedSilkPrimitives']
            assert sum(cov['smdBySide'].values())==cov['checkedSmdPads']
            assert not review['fabricationApproved'] and not review['applied']
            assert review['sheetReview']['status']=='available' and not review['fabricationApproved']
            options = dict(usb_role='sink-ic', shield_stitching=False, power_case='../unused.json',
                           delivery='not-read', reference='not-read', page=2, start=4)
            args = dict(options, limit=9, chinese_frames=True)
            all_hits = []
            while args is not None:
                part = await call('design_review', **args)
                assert part['status']=='partial' and not part['fabricationApproved'] and not part['applied']
                assert part['total']==review['total'] and part['offset']==len(all_hits)
                assert part['sheetSha256']==review['sheetReview']['sheetSha256']
                assert all(part[k]==bound[k] for k in ('projectSha256','pcbSha256'))
                assert all(row['status']=='unchecked' for row in part['uncheckedRequests'])
                assert {r['input'] for r in part['uncheckedRequests']} == (set(options) if not all_hits else set())
                all_hits.extend(part['findings'])
                args = part['nextArguments']
                if args is not None:
                    assert args == dict(offset=len(all_hits), limit=9, chinese_frames=True)
                    assert part['nextOffset']==len(all_hits) and part['findings'] and len(all_hits)<part['total']
                else:
                    assert part['nextOffset'] is None
            assert len(all_hits)==review['total'] and all_hits[:25]==review['findings']
            for offset in range(0, len(all_hits), 100):
                chunk = await call('design_review', limit=100, offset=offset)
                assert chunk['findings']==all_hits[offset:offset+100]
            assert (await call('design_review', sheet='bad.esch2', **options))['status']=='unavailable'
            facts = (await call('pcb_context', include_review=True, limit=5))['reviewFacts']
            assert facts['nets'] and 'branchCount' in facts['nets'][0]
            print('PASS all findings:',len(all_hits),'corners',review['coverage']['corners'])
            assert snapshot(project)==before
            print('PASS', name, bound['parts'], 'components', context['total'], 'objects; top/bottom PNG; partial review; unchanged', len(before), 'files')


if __name__ == '__main__':
    corners()
    rotations()
    sides()
    tangents()
    if len(sys.argv) > 1:
        asyncio.run(replay(Path(sys.argv[1]).resolve(), sys.argv[2:]))
