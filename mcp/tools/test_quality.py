"""Offline negative controls plus optional same-version native export replays."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from types import SimpleNamespace
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_snapshot import CLI, REVIEW, build, smoke, verify
from src.banyu.core.values import MIL_MM, project_fingerprint
from src.banyu.knowledge.exports import verified_artwork
from src.banyu.knowledge.fabrication import verify_outline
from src.banyu.review.artwork import SilkLimits, _check_tracks, _clearance, _connector_identities, _distances
from src.banyu.review.progress import Findings, _arc_evidence
from src.banyu.review.thermal import LdoScenario, thermal
from src.banyu.verification.reports import DRC_GROUPS, _summary
from src.banyu.easyeda.board import Layout
from src.banyu.pcb.paths import PathPair, path_evidence, summarize_paths
from src.banyu.review.geometry import _corners
from src.banyu.workspace.project import observation_snapshot, snapshot


def reject(fn):
    try:
        fn()
    except (ValueError, OSError):
        return
    raise AssertionError('invalid snapshot accepted')


def track_grid():
    def copper(side, body):
        return (f'G04 Layer: {side}Layer*\n%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.20000*%\n'
                f'G04 Copper Start*\nG04 Track Start*\nD10*\n{body}G04 Track End*\nM02*').encode()
    def segment(x):
        return f'X{x}Y-200000D02*\nX300000Y400000D01*\n'
    def line(x):
        return dict(layerId=1, startX=3/MIL_MM, startY=4/MIL_MM, endX=x/MIL_MM,
                    endY=-2/MIL_MM, width=(.2+1e-13)/MIL_MM)
    def check(body, *rows):
        b = SimpleNamespace(pcb={('LINE', str(i)):row for i,row in enumerate(rows)})
        return _check_tracks(b, dict(GTL=copper('Top',body), GBL=copper('Bottom','')))
    a, b = segment(100150), segment(100151)
    assert check(a,line(1.001496)) == dict(GTL=1,GBL=0)
    assert check(a,line(1.001505)) == check(b,line(1.001505))
    assert check(a+a,line(1.00150),line(1.00150))['GTL'] == 2
    reject(lambda: check(a+b,line(1.001505),line(1.00151)))
    reject(lambda: check(a+a,line(1.00150)))
    reject(lambda: check(a,line(1.00150),line(1.00150)))
    reject(lambda: check(a,line(1.001506)))
    reject(lambda: check(a,dict(line(1.00150),width=.20001/MIL_MM)))
    reject(lambda: check('%LPC*%\n'+a,line(1.00150)))
    print('PASS reversed track, old bin boundary, half-grid, ambiguity, multiplicity, endpoint, width, polarity')


def silk_controls():
    from shapely.geometry import box
    ink = box(0,0,1,1)
    windows = [box(x,.1,x+.05,.9) for x in (.97,1,1.1,1.15,1.35,1.5,1.7)]
    plain = _distances(ink,windows,None)
    assert 'screenMm' not in plain and 'positiveBelowScreen' not in plain and len(plain['nearest']) == 6
    assert [r['relation'] for r in plain['nearest'][:3]] == ['intersecting','touching','separated']
    reject(lambda: _distances(ink,[],None))
    for bad in (0, -1, True, '0.1', float('nan'), float('inf'), 101):
        reject(lambda: SilkLimits(window_mm=bad))
        reject(lambda: SilkLimits(exposed_pad_mm=bad))
    reject(lambda: SilkLimits(approved=True))
    limits = SilkLimits(window_mm=.15,exposed_pad_mm=.11)
    face = SimpleNamespace(flashes={'A':box(1.11,.2,1.13,.8),'B':box(1.07,.2,1.12,.8),'C':box(2,.1,3,.9)})
    reject(lambda: _clearance({},1,ink,face,None,limits))
    with patch('src.banyu.review.artwork.surface', side_effect=lambda _,s,k:k), \
            patch('src.banyu.review.artwork.shapes', side_effect=lambda k:[ink] if k=='O' else windows):
        row = _clearance({},1,box(.25,-1,2,2),face,None,limits)
    assert row['intersectingWindows']==row['touchingWindows']==row['positiveBelowScreen']==1
    assert row['boardEdge']['extendsOutside'] and row['boardEdge']['outsideAreaMm2']==.25
    pads = row['exposedPads']
    assert pads['pads']==2 and pads['minimumGapMm']==.1 and pads['nearest'][0]['pad']=='B'
    assert pads['withoutOpening']==pads['positiveBelowScreen']==1 and pads['screenMm']==.11
    f = Findings()
    for side in (1,2):
        f.add(dict(level='unknown',code='silk_arc_direction_unknown',pad=dict(layer=side)))
    clear = dict(windows=1,intersectingWindows=0,touchingWindows=0)
    for bottom in ({},dict(clear,touchingWindows=1),dict(clear,intersectingWindows=1)):
        cam = dict(status='partial',silk=dict(top=clear,bottom=bottom))
        assert _arc_evidence(f,cam)=={1:1} and not _arc_evidence(f,dict(cam,status='unverified'))
    print('PASS area, touch, separate screens, exact threshold, absent layer, overhang and same-side evidence')


def connector_pages(root):
    from src.banyu.knowledge.checks import HRO
    pages = {'first.esch2':'a','second.esch2':'b'}
    for file, name in pages.items():
        (root/file).write_bytes(name.encode())
    plan = dict(root=root,sheetIds=pages,files={f:sha256(n.encode()).hexdigest() for f,n in pages.items()})
    component = {('COMPONENT','c'):{},('ATTR','attr'):dict(key='Designator',parentId='c',value='J')}
    objects = {'a':{},'b':component}
    def parts(board, rows, raw, ambiguous):
        return {'J':dict(verified=HRO if rows else ())}, ['J']
    with patch('src.banyu.review.artwork.page_objects', side_effect=lambda data,key:objects[key]), \
            patch('src.banyu.review.artwork.saved_parts', side_effect=parts):
        assert _connector_identities(plan,None)=={'J':HRO}
        objects['a'] = component
        assert _connector_identities(plan,None)=={'J':()}
        reject(lambda: _connector_identities(dict(plan,sheetIds={'first.esch2':'a'}),None))
        (root/'first.esch2').write_bytes(b'changed')
        reject(lambda: _connector_identities(plan,None))
    print('PASS unique connector on second page, duplicates, missing and stale page')


def bends():
    b = Layout.__new__(Layout)
    b.parts = {'X': dict(id='X', footprint='f', layer=1, angle=0, xMm=0, yMm=0)}
    b.footprints = {'f': {('PAD','p'): dict(layerId=1, centerX=0, centerY=0, num='1', padAngle=0,
                            defaultPad=dict(padType='RECT', width=20, height=10, radius=100))}}
    b.nets = {('X','p'): ('1','V')}
    def check(x, y, side=1, net='V', dx=0, branch=False, via=False):
        def line(a, z, h=0):
            return dict(startX=x+h, startY=y, endX=x+a, endY=y+z, layerId=side, netName=net)
        b.pcb = {('LINE','a'):line(50,0), ('LINE','b'):line(0,50,dx)}
        if branch:
            b.pcb['LINE','c'] = line(-50,0)
        if via:
            b.pcb['VIA','v'] = dict(viaType='NORMAL', centerX=x+1, centerY=y, viaDiameter=6, netName='V')
        cov = {}
        hits = list(_corners(b,cov))
        return hits, cov
    assert check(8,0)[1]['corners']['inPad']==1
    assert check(9,4.9)[0][0]['code']=='right_angle'
    assert check(8,0,2)[1]['corners']['outside']==1
    assert check(8,0,net='X')[0] and check(8,0,branch=True)[1]['corners']['branches']==1
    assert check(24,0,via=True)[1]['corners']['inVia']==1
    assert check(0,0,dx=.01)[1]['nearCorners']['sameTerminal']==1 and not check(0,0,dx=.01)[0]
    assert check(0,0,dx=.05)[1]['nearCorners']['count']==0
    pads = [dict(kind='pad', layer=1, ref='A', pin=str(i), id=str(i), x=x, y=x, net='V')
            for i,x in enumerate((0,10))]
    traces = [dict(kind='trace', layer=1, id=str(i+3), net='V', width=2, start=p, end=q)
              for i,(p,q) in enumerate([([0,0],[0,10]),([0,10],[10,10])])]
    rows = path_evidence(dict(objects=pads+traces, copperLayers=[1,2]), [PathPair(start='A.0',end='A.1')])
    assert abs(summarize_paths(rows)['paths'][0]['planarToDirectRatio'] - 2**.5)<1e-9
    print('PASS pad, via, side, net, round corner, branch, near endpoint, exact detour')


def cam_controls():
    from types import SimpleNamespace
    from shapely.geometry import LineString, Point, Polygon, box
    from src.banyu.knowledge.fabrication import _recover_region
    from src.banyu.review.cam import Pad, mapped, slot_axis, surface
    from src.banyu.review.decoupling import DecouplingPair, endpoints, Topology
    from src.banyu.review.surfaces import _minimum_gap, reference

    reject(lambda: _recover_region(Polygon([(0,0), (2,2), (2,0), (0,2)])))
    reject(lambda: surface({}, 2, 'P'))
    reject(lambda: surface({'GBP': b'G04 Layer: TopPasteMaskLayer*'}, 2, 'P'))
    assert _minimum_gap([box(0,0,1,1), box(1,0,2,1)]) == 0
    assert _minimum_gap([box(0,0,1,1), box(1.2,0,2,1)]) == .2
    assert _minimum_gap([box(0,0,1,1)]) is None
    pads = {}
    for ref, side in [('X',1), ('Y',2)]:
        for pin, net in [('1','P'), ('2','R')]:
            p = Pad(ref, pin, net, side, Point(int(pin), 0), {}, {})
            pads[p.label] = p
    pair = DecouplingPair(supply=dict(start='X.1', end='Y.1', net='P'),
                          ground=dict(start='X.2', end='Y.2', net='R'))
    assert len(endpoints(pair, pads)) == 2
    pair.supply.net = 'R'
    reject(lambda: endpoints(pair, pads))
    pair.supply.net = 'P'
    pair.ground.end = 'Y.1'
    reject(lambda: endpoints(pair, pads))
    reject(lambda: DecouplingPair.model_validate(dict(pair.model_dump(), approved=True)))
    reject(lambda: mapped([box(0,1,2,3)], {'X.1': pads['X.1']}))
    reject(lambda: mapped([box(0,-1,3,1)], {k:v for k,v in pads.items() if v.side==1}))
    hole = dict(width=2, height=1)
    pad = Pad('Z', '1', 'R', 12, Point(0,0), dict(hole=hole, padAngle=0, relativeAngle=90),
              dict(angle=270, layer=1))
    slot = LineString([(-1,0), (1,0)])
    assert slot_axis(pad, slot) == 0
    pad.raw['relativeAngle'] = 0
    reject(lambda: slot_axis(pad, slot))
    hole.update(width=1, height=2)
    assert slot_axis(pad, slot) == 0
    pad.raw['padAngle'] = 90
    reject(lambda: slot_axis(pad, slot))
    face = SimpleNamespace(side=1, pads={k:v for k,v in pads.items() if v.side==1},
                           regions=[box(0,-1,3,1)], normalized=0)
    board = SimpleNamespace(pcb={})
    drills = SimpleNamespace(vias={}, cut=Point(0,0).buffer(.05), barrels={})
    reject(lambda: reference(board,face,drills,'P',['R']))
    face.regions = [box(.5,-1,1.4,1),box(1.5,-1,2.5,1)]
    reject(lambda: reference(board,face,drills,'bad',['R']))
    reject(lambda: reference(board,face,drills,'P',['P']))
    assert reference(board,face,drills,'P',['R'])['rows'][0]['status']=='unchecked'
    face.copper = box(.5,-1,1.4,1).union(box(1.5,-1,2.5,1))
    bottom = SimpleNamespace(pads={k:v for k,v in pads.items() if v.side==2}, copper=face.copper)
    topology = Topology({1:face,2:bottom},drills)
    assert topology.route(pads['X.1'],pads['Y.1'])['status']=='unknown'
    drills.holes = [drills.cut]
    drills.barrels = {0:('v','P')}
    reject(lambda: Topology({1:face,2:bottom},drills))
    print('PASS ambiguous fill, side, aperture, pair, rotation, mixed copper, missing seed and barrel')


def assembly_controls():
    from src.banyu.review.assembly import assembly_evidence
    from src.banyu.review.surfaces import track_projection
    from shapely.geometry import LineString, box

    def page(sid, ref):
        def row(kind, uid, **obj):
            return json.dumps(dict(type=kind, id=uid))+'||'+json.dumps(obj)+'|'
        return '\n'.join([
            row('DOCHEAD', None, docType='SYMBOL', uuid='lib'),
            row('TEXT', 'lib', value='R1'),
            row('DOCHEAD', None, docType='SCH_PAGE', uuid=sid),
            row('COMPONENT','c'), row('ATTR','r',parentId='c',key='Designator',value=ref),
            row('ATTR','v',parentId='c',key='Value',value='0'),
            row('ATTR','a',parentId='c',key='Add into BOM',value='yes'),
            row('TEXT','del',value='R1'), '{"type":"TEXT","id":"del"}|||',
            row('TEXT','n',value='R10 / XR1'), row('TEXT','pair',value='选装R1/R2，禁止同装')
        ]).encode()

    board = SimpleNamespace(parts={'R1':dict(id='a'),'R2':dict(id='b')}, digest='test',
                            nets={('a','p'):('1','A'), ('b','q'):('2','A')})
    with TemporaryDirectory() as tmp:
        p, q = Path(tmp)/'p.esch2', Path(tmp)/'q.esch2'
        p.write_bytes(page('p','R1'))
        plan = dict(root=tmp, projectSha256='test', files=snapshot(Path(tmp)), sheetId='p')
        def check(*refs):
            return assembly_evidence(plan, board, refs)
        reject(lambda: check('R1','R1'))
        r = check('R1','missing')
        assert r['status']=='partial' and r['rows'][1]['status']=='unchecked'
        assert [v['id'] for v in r['notes']]==['pair'] and r['nets']['A']['count']==2
        assert not r['populationVerified'] and not r['exportedBomVerified']
        q.write_bytes(page('q','R2'))
        plan.update(files=snapshot(Path(tmp)),sheetIds={p.name:'p', q.name:'q'})
        r = check('R1','R2')
        assert len(r['sources'])==2 and r['status']=='saved_only' and r['noteCount']==2
        q.write_bytes(page('q','R1'))
        reject(lambda: check('R1'))
        plan['files'] = snapshot(Path(tmp))
        assert check('R1')['rows'][0]['status']=='unchecked'
        q.write_bytes(page('q','R2').replace(b'Add into BOM',b'other'))
        plan['files'] = snapshot(Path(tmp))
        assert check('R2')['rows'][0]['status']=='partial'
    segment = LineString([(0,0),(2,0)])
    copper = box(-1,-.001,3,.001)
    wide = track_projection([(segment, 8)], copper)
    assert track_projection([(segment, 4),(segment, 8)], copper)==wide
    assert wide['outsideTrackMm2']>0 and segment.difference(copper).is_empty
    print('PASS assembly pages, deleted text, exact references, ambiguity, missing BOM flag and track union')


def paired_paths():
    from types import SimpleNamespace
    from shapely.geometry import Point, box
    from src.banyu.core.values import MIL_MM
    from src.banyu.review.cam import Pad
    from src.banyu.review.decoupling import DecouplingPair, decoupling, reference_groups
    from src.banyu.review.signal_paths import signal_paths

    pair = DecouplingPair(supply=dict(start='X.1', end='Y.1', net='P'),
                          ground=dict(start='X.2', end='Y.2', net='R'))
    pads, faces, pcb = {}, {}, {}
    board = SimpleNamespace(pcb=pcb)
    for side, ref, x in [(1, 'X', 0), (2, 'Y', 100)]:
        face = SimpleNamespace(side=side, pads={}, flashes={}, copper=box(-.3,-.3,2.9,.3).union(box(-.3,-1.3,2.9,-.7)))
        faces[side] = face
        for pin, net, y in [('1','P',0), ('2','R',1)]:
            pad = Pad(ref, pin, net, side, Point(x*MIL_MM,-y), {}, {})
            pads[pad.label] = face.pads[pad.label] = pad
            face.flashes[pad.label] = pad.point.buffer(.21)
            pcb['LINE', ref+pin] = dict(netName=net, layerId=side, width=4,
                                        startX=x, startY=y/MIL_MM, endX=50, endY=y/MIL_MM)
    holes = [Point(50*MIL_MM,-y).buffer(.1) for y in (0,1)]
    drills = SimpleNamespace(holes=holes,cut=holes[0].union(holes[1]),barrels={0:('v0','P'),1:('v1','R')})
    for i, (_, net) in drills.barrels.items():
        pcb['VIA', 'v'+str(i)] = dict(netName=net, viaType='NORMAL', centerX=50, centerY=i/MIL_MM,
                                       holeDiameter=.2/MIL_MM, viaDiameter=.4/MIL_MM)
    def measure():
        report = decoupling(board, [pair], pads, faces, drills)
        assert not report['electricalConnectivityVerified'] and report['postDrill']['identified']==4
        return report['rows'][0]
    row = measure()
    with patch.dict(drills.barrels, {0:('via:v0','P'),1:('via:v1','R')}), patch.object(
            drills, 'vias', {'v1':(Point(1.27,-1),'R')}, create=True):
        group = reference_groups(faces, drills, 'R')
        assert group['groupCount']==1 and group['viaOnlyCount']==0 and group['groups'][0]['padCount']==2
        assert not group['electricalConnectivityVerified']
        with patch.dict(faces[1].pads, {}, clear=True), patch.dict(faces[2].pads, {}, clear=True):
            isolated = reference_groups(faces, drills, 'R')
            assert isolated['viaOnlyCount']==1 and isolated['groups'][0]['viaIds']==['v1']
        reject(lambda: reference_groups({1:faces[1]}, drills, 'R'))
        reject(lambda: reference_groups(faces, drills, 'absent'))
    for leg in ('supply','ground'):
        chain = row[leg]['chain']
        assert chain['kind']=='center_2um' and chain['viaTransitions']==1 and chain['planarMm']==2.54
        assert row[leg]['copperTopology']['minimumBarrels']==1
    # Same-net spur, a second via off the chain, a narrow strip and a gap on the other face.
    pcb['LINE','spur'] = dict(pcb['LINE','X1'], endX=0, endY=30)
    drills.vias = {'v0': (Point(1.27,0),'P'), 'v1': (Point(1.27,-1),'R'), 'spare': (Point(0,-.762),'P')}
    areas = {1:box(-.3,-.01,1.4,.01), 2:box(1.8,-1,3,1)}
    def paths(*legs):
        return signal_paths(board, legs, pads, faces, drills, areas, 'R', ['P'])
    result = paths(pair.supply, pair.ground, pair.supply.model_copy(update={'end':'Y.2'}))
    assert result['status']=='partial' and not result['electricalConnectivityVerified']
    row, bad, wrong = result['rows']
    assert bad['status']==wrong['status']=='unchecked' and 'outsideMm' not in wrong
    assert row['chain']['orderedIds']==['X1','v0','Y1'] and row['offPathViaIds']==['spare']
    assert row['transitions']==[dict(id='v0', fromSide='top', toSide='bottom', atMm=[1.27,0],
                                     nearestReferenceVia=dict(id='v1', centerDistanceMm=1))]
    with patch.dict(drills.vias, {'v0':drills.vias['v0']}, clear=True):
        assert paths(pair.supply)['rows'][0]['transitions'][0]['nearestReferenceVia'] is None
    with patch.dict(drills.vias, {'tie':(Point(1.27,1),'R')}):
        assert paths(pair.supply)['rows'][0]['transitions'][0]['nearestReferenceVia']['id']=='tie'
    top, bottom = [row['bySignalSide'][s] for s in ('top','bottom')]
    assert top['lengthMm']==bottom['lengthMm']==1.27 and bottom['outsideMm']==row['outsideMm']==.53
    assert top['outsideMm']==0 and top['outsideTrackMm2']>0 and bottom['gapCount']==1
    assert bottom['largestGaps'][0]['lengthMm']==.53
    reverse = pair.supply.model_copy(update={'start':'Y.1','end':'X.1'})
    back, = paths(reverse)['rows']
    assert back['bySignalSide']==row['bySignalSide'] and back['transitions'][0]['fromSide']=='bottom'
    assert paths(pair.supply, reverse, pair.supply)['branchPairs']['count']==0
    split = Pad('Z','1','P',1,Point(50*MIL_MM,-30*MIL_MM),{}, {})
    tap = Pad('Z','2','P',1,Point(50*MIL_MM,0),{}, {})
    alt = pair.supply.model_copy(update={'end':split.label})
    short = pair.supply.model_copy(update={'end':tap.label})
    with patch.dict(pads,{p.label:p for p in (split,tap)}), patch.dict(
            faces[1].flashes,{p.label:p.point.buffer(.21) for p in (split,tap)}), patch.dict(
            pcb,{('LINE','fork'):dict(pcb['LINE','X1'], startX=50, endY=30)}):
        fork, contained, _ = paths(pair.supply, alt, short)['branchPairs']['rows']
        assert fork['status']=='geometry_only' and fork['sharedSteps']==1
        assert fork['tails']==[dict(index=0, planarMm=1.27, viaTransitions=1),
                               dict(index=1, planarMm=.762, viaTransitions=0)]
        assert contained['status']=='unchecked' and 'tails' not in contained
        many = paths(*([alt,pair.supply]*5))['branchPairs']
        assert many['count']==25 and many['truncated'] and len(many['rows'])==16
        pcb['LINE','fork']['endY']=28
        assert paths(pair.supply,alt)['branchPairs']['rows'][0]['status']=='unchecked'
    assert result['branchPairs']['rows'][0]['status']=='unchecked'
    print('PASS branch lengths, via after split, contained leg, offset, missing chain and pair limit')
    with patch.dict(areas, {1:areas[1]}, clear=True):
        reject(lambda: paths(pair.supply))
    pcb['LINE','X1']['startX'] = 4
    candidate = measure()['supply']['chain']
    assert candidate['status']=='candidate' and candidate['kind']=='in_pad_offset' and candidate['planarMm']==2.4384
    assert paths(pair.supply)['rows'][0]['status']=='candidate'
    pcb['LINE','X1']['startX'] = 10
    branch = measure()['supply']
    assert branch['chain']['status']=='unknown' and branch['copperTopology']['status']=='nominal'
    assert paths(pair.supply)['status']=='unchecked'
    print('PASS signal legs, spur, via, narrow reference, gap, direction, wrong net, missing side and chain')
    print('PASS two explicit legs, through via, offset candidate and absent chain with nominal topology')


def drill_controls(board, art):
    from src.banyu.knowledge.checks import HRO
    from src.banyu.knowledge.exports import PROBE
    from src.banyu.knowledge.manufacturing import PTH, VIA
    from src.banyu.review.cam import Drills, fixed_slots, pads_of
    pads = pads_of(board)
    drills = Drills(board, art, pads, [])
    reject(lambda: Drills(board, art, pads, ['extra.drl']))
    reject(lambda: Drills(board, dict(art, G1=b'inner'), pads, []))
    reject(lambda: Drills(board, dict(art, **{PTH:art[PTH].replace(b'M30', b'X0.0Y0.0\nM30')}), pads, []))
    for key in (PTH, VIA):
        line = next(s for s in art[key].splitlines() if s.startswith(b'X'))
        duplicate = art[key].replace(line, line+b'\n'+line, 1)
        reject(lambda: Drills(board, dict(art, **{key:duplicate}), pads, []))
    for label in drills.slots:
        pad = pads[label]
        fp = board.footprints[pad.part['footprint']]['META','META']['title']
        if fp != HRO[2]:
            continue
        def slots(data=art, identity=HRO):
            return fixed_slots(board, pad.ref, identity, data, pads, drills)
        assert len(slots()['rows']) == 4
        reject(lambda: slots(identity=()))
        reject(lambda: slots({k:v for k,v in art.items() if k!=PROBE}))
        probe = json.loads(art[PROBE])
        for r in probe['pins']['rows']:
            if r[1] == pad.ref+'_'+pad.pin:
                r[1] = pad.ref+'_changed'
        reject(lambda: slots(dict(art, **{PROBE:json.dumps(probe).encode()})))
        pad.part['layer'] = 2
        reject(slots)
        pad.part['layer'] = 1
        pad.raw['relativeAngle'] += 90
        reject(lambda: Drills(board, art, pads, []))
        pad.raw['relativeAngle'] -= 90
        break
    print('PASS unknown drill, inner layer, orphan hole, duplicate hole, extra via and slot guards')


def safeguards():
    files = {'board': 'a'*64}
    current = dict(files=files, pcb='board')
    detail = dict(state='passed', totalCount=0, checkedAt=1, violations=[], failedItems=0,
                  groups=[dict(name=g, count=0) for g in sorted(DRC_GROUPS)])
    report = dict(erc=[], errors=[], detailed=detail, projectSha256=project_fingerprint(files), pcbSha256=files['board'])
    assert _summary(report, current)['status']=='passed'
    detail.update(state='failed', totalCount=40, violations=[{}]*40)
    assert _summary(report, current)['status']=='failed'
    report['projectSha256'] = 'b'*64
    assert _summary(report, current)['status']=='stale'
    b = Layout.__new__(Layout)
    b.parts = {'X': {}}
    args = dict(ref='X',vin_max_v=5.25,vout_min_v=3.3,external_ma=150,onboard_output_ma=80,
                ground_ma=.08,ambient_c=40,theta_ja_c_w=184,screen_c=125)
    def calc(**changes):
        return thermal(b,LdoScenario(**dict(args,**changes)))
    assert abs(calc()['junctionC']-122.60128)<1e-7 and abs(calc()['dissipationW']-.44892)<1e-8
    assert calc(screen_c=120)['headroomC']<0 and calc(theta_ja_c_w=220.8)['junctionC']>139
    assert calc(ref='UNKNOWN')['status']=='unchecked' and calc(vin_max_v=3)['status']=='unchecked'
    reject(lambda: calc(ground_ma=-1))
    reject(lambda: calc(onboard_output_ma=True))
    reject(lambda: calc(theta_ja_c_w=float('nan')))
    print('PASS contradictory DRC counts, stale project, thermal assumptions, screening sensitivity')


def server(runtime, root, errlog=sys.stderr):
    return stdio_client(StdioServerParameters(command=sys.executable, args=[
        '-I','-B','-X','utf8', str(runtime/'src/banyu/stdio.py'), '--workspace', str(root)], cwd=str(root)), errlog=errlog)


async def missing(runtime, root, expected_errors):
    async with server(runtime,root,expected_errors) as streams, ClientSession(*streams) as c:
        await c.initialize()
        for name in (CLI, REVIEW):
            file = runtime/name
            original = file.read_bytes()
            for payload in (None, b'  '):
                if payload is None:
                    file.unlink()
                else:
                    file.write_bytes(payload)
                reject(lambda: verify(runtime))
                if name == CLI:
                    res = await c.call_tool('banyu_design_guide', dict(stage='cli'))
                    assert not res.isError and res.structuredContent['status']=='unavailable'
                    assert 'guide' not in res.structuredContent and name in res.structuredContent['message']
                calls = [c.get_prompt('banyu_cli_operator' if name==CLI else 'banyu_hardware_review')]
                if name == CLI:
                    calls.append(c.read_resource('banyu://design/cli'))
                for request in calls:
                    try:
                        await request
                    except McpError as exc:
                        assert '指南不可用' in str(exc), str(exc)
                    else:
                        raise AssertionError('missing document was served')
            file.write_bytes(original)
        assert (await c.call_tool('banyu_design_guide',dict(stage='cli'))).structuredContent['guide']
    verify(runtime)
    print('PASS missing and blank dependencies rejected by manifest, tool, prompts and resource')


async def replay(runtime, root, project, export, reference, signals):
    before = snapshot(project)
    shutil.copytree(project, root/'sample')
    plan, _, board = observation_snapshot(next((root/'sample').glob('*.eprj3')), geometry_only=True)
    art, _ = verified_artwork(export.read_bytes(), plan)
    drill_controls(board, art)
    original = board.edge
    board.edge = original.buffer(0.05)
    reject(lambda: verify_outline(board, art['GKO']))
    board.edge = original
    segment = next(t for (kind,_),t in board.pcb.items() if kind=='LINE')
    segment['width'] += 1
    reject(lambda: _check_tracks(board, art))
    record = json.loads(export.read_bytes())
    shutil.copyfile(export, root/'native.json')
    async with server(runtime,root) as streams, ClientSession(*streams) as c:
        await c.initialize()
        async def call(tool, **args):
            result = await c.call_tool('banyu_'+tool,args)
            assert not result.isError, str(result.content[0])[:180]
            return result.structuredContent
        leg = dict(start='X.1',end='Y.1',net='P')
        for invalid in ([], [leg]*17, [dict(leg, passed=True)], [dict(leg, start=1)]):
            assert (await c.call_tool('banyu_design_review', dict(signal_paths=invalid))).isError
        assert (await call('design_review',sheet='bad.esch2',signal_paths=[leg]))['status']=='unavailable'
        specimen = dict(supply=leg,ground=dict(start='X.2',end='Y.2',net='R'))
        for invalid in ([], [specimen]*17, [dict(specimen, extra=True)], [dict(specimen, supply=dict(leg, net=1))]):
            assert (await c.call_tool('banyu_design_review', dict(decoupling_pairs=invalid))).isError
        assert (await call('design_review',sheet='bad.esch2',decoupling_pairs=[specimen]))['status']=='unavailable'
        bound = await call('open_project',project='sample')
        assert bound['status']=='bound' and bound['projectSha256']==record['projectSha256']
        for invalid in ([], ['X']*17, [''], [42]):
            assert (await c.call_tool('banyu_design_review', dict(assembly_refs=invalid))).isError
        assert (await call('design_review', assembly_refs=['X','X']))['status']=='unavailable'
        labels = [next(iter(board.parts))]
        saved = await call('design_review', assembly_refs=labels)
        assert saved['assemblyEvidence']['projectSha256']==bound['projectSha256']
        assert not saved['assemblyEvidence']['populationVerified'] and 'manufacturingEvidence' not in saved
        if saved.get('nextArguments'):
            assert saved['nextArguments']['assembly_refs']==labels
        opts = dict(reference_net=reference, signal_nets=signals, shield_stitching=False)
        assert (await call('design_review',signal_paths=[leg]))['manufacturingEvidence']['status']=='unchecked'
        no_export = await call('design_review',decoupling_pairs=[specimen])
        assert no_export['manufacturingEvidence']['status']=='unchecked'
        # Synthetic SDK schema probe only. No device-specific claim for this reference.
        scenario = dict(ref=next(iter(board.parts)), vin_max_v=5.25, vout_min_v=3.3, external_ma=150,
                        onboard_output_ma=80, ground_ma=.08, ambient_c=40, theta_ja_c_w=184, screen_c=125)
        absent = await call('design_review', ldo_scenario=scenario, **opts)
        assert absent['thermalScenario']['status']=='scenario_only'
        assert abs(absent['thermalScenario']['junctionC']-122.60128)<1e-7
        assert absent['manufacturingEvidence']['status']=='unchecked'
        full = await call('design_review',native='native.json',**opts)
        cam = full['manufacturingEvidence']
        assert full['status']=='partial' and not full['fabricationApproved'] and not full['applied']
        assert cam['status']=='partial' and cam['gerberSha256']==record['gerberSha256'], cam
        assert not cam['sourceAuthenticated'] and not cam['fabricationApproved']
        assert cam['referenceCopper']['status']=='geometry_only', cam['referenceCopper']
        ref = cam['referenceCopper']
        assert all(row['status']=='measured' and row['lengthMm']==row['topLengthMm'] for row in ref['rows'])
        assert ref['rows']==ref['bySignalSide']['top']['rows']
        assert ref['bySignalSide']['bottom']['referenceSide']=='top'
        for row in ref['bySignalSide']['bottom']['rows']:
            expected = any(k=='LINE' and t['layerId']==2 and t['netName']==row['net'] for (k,_),t in board.pcb.items())
            assert row['status']==('measured' if expected else 'unchecked')
        assert cam['drillMapping']['status']=='geometry_only'
        assert all(s['status']=='geometry_only' for s in cam['stencil'].values())
        assert 'decoupling' not in cam and 'paths' not in ref
        wrong = await call('design_review', native='native.json', signal_paths=[leg], **opts)
        probe = wrong['manufacturingEvidence']['referenceCopper']
        assert probe['paths']['status']=='unchecked' and probe['bySignalSide']==ref['bySignalSide']
        if wrong.get('nextArguments'):
            assert wrong['nextArguments']['signal_paths']==[leg]
        for side in ('top','bottom'):
            view = await call('pcb_preview',native='native.json',side=side,pixels=960)
            assert view['projectSha256']==bound['projectSha256'] and view['gerberSha256']==cam['gerberSha256']
            assert cam['silk'][side]['windows']==view['maskOpenings']
        for key in ('projectSha256','pcbSha256','gerberSha256','format'):
            value = 'banyu-gerber-v1' if key=='format' else '0'*64
            (root/'bad.json').write_text(json.dumps(dict(record,**{key:value})),encoding='utf8')
            bad = await call('design_review',native='bad.json',signal_paths=[leg],**opts)
            assert bad['status']=='partial' and bad['findings']==full['findings']
            assert bad['manufacturingEvidence']['status']=='unverified' and 'silk' not in bad['manufacturingEvidence']
            view = await c.call_tool('banyu_pcb_preview',dict(native='bad.json'))
            assert view.isError and not any(block.type=='image' for block in view.content)
        page = next((root/'sample').rglob('*.esch2'))
        page.write_bytes(page.read_bytes()+b'\n')
        stale = await call('design_review',native='native.json',assembly_refs=labels,**opts)
        assert 'assemblyEvidence' not in stale
        assert stale['status']=='stale' and 'manufacturingEvidence' not in stale and not stale['fabricationApproved']
        new = await call('open_project', project='sample')
        assert new['pcbSha256']==bound['pcbSha256'] and new['projectSha256']!=bound['projectSha256']
        assert (await call('design_review',native='native.json',**opts))['manufacturingEvidence']['status']=='unverified'
    assert snapshot(project)==before
    print('PASS CAM and negative controls:',json.dumps(cam,ensure_ascii=False))


async def main(args):
    track_grid()
    silk_controls()
    with TemporaryDirectory() as tmp:
        connector_pages(Path(tmp))
    bends()
    safeguards()
    cam_controls()
    assembly_controls()
    paired_paths()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        runtime = root/'runtime'
        build(runtime)
        reject(lambda: build(runtime))
        extra = runtime/'src/extra.py'
        extra.write_bytes(b'# not in the inventory')
        reject(lambda: verify(runtime))
        extra.unlink()
        await smoke(runtime)
        print('PASS isolated runtime',verify(runtime))
        work = root/'work'
        work.mkdir()
        with TemporaryFile(mode='w+',encoding='utf8') as expected_errors:
            await missing(runtime,work,expected_errors)
        if args.project:
            await replay(runtime,work,args.project.absolute(),args.native,args.reference,args.signals)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--project',type=Path)
    ap.add_argument('--native',type=Path)
    ap.add_argument('--reference')
    ap.add_argument('--signals',nargs='+')
    args = ap.parse_args()
    if any(vars(args).values()) and not all(vars(args).values()):
        ap.error('specify project, native, reference and signals together')
    asyncio.run(main(args))
