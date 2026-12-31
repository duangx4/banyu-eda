"""Public synthetic regression for saved sheets, combined proposals and via limits."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_comparison import BASE, board, compare_candidates
from src.banyu.reader import Reader
from src.banyu.pcb.coordination import Routes, route_preview
from src.banyu.pcb.extract import footprint_hole
from src.banyu.pcb.npth import track_screen
from src.banyu.pcb.placement import project_board
from src.banyu.pcb.via_limits import size_screen
from src.banyu.workspace.project import snapshot


def sheets(root):
    sample = root / 'sample'
    shutil.copytree(BASE / 'examples/synthetic/copies/baseline', sample)
    project = next(sample.glob('*.eprj3'))
    doc = json.loads(project.read_bytes())
    reader = Reader(root)
    assert reader.open_project('sample')['status'] == 'bound'
    original = reader.bound.plan
    assert original['sheetId'] and 'sheetIds' not in original
    page = next(sample.rglob('*.esch2'))
    second = page.with_name('Second.esch2')
    key, value = next(iter(doc['profile']['sheets'].items()))
    new_key = key + '-second'
    second.write_bytes(page.read_bytes().replace(key.encode(), new_key.encode()))
    assert reader.open_project('sample')['status'] == 'unavailable'
    doc['profile']['sheets'][new_key] = dict(value, uuid=new_key, title=second.stem)
    def bind(document):
        project.write_text(json.dumps(document), encoding='utf8')
        return reader.open_project('sample')
    opened = bind(doc)
    assert opened['status'] == 'bound', opened
    assert opened['sheetCount'] == 2 and reader.bound.plan['sheetId'] is None
    assert opened['pcbSha256'] == original['pcbSha256'] and opened['projectSha256'] != original['projectSha256']
    before = snapshot(sample)
    review = reader.design_review(reference='irrelevant.pdf')
    assert review['status'] == 'partial' and not review['fabricationApproved'], review.get('message')
    assert len(review['sheetReviews']) == 2 and review['uncheckedRequests'][0]['input'] == 'reference'
    assert {r['sheet'] for r in review['sheetReviews']} == set(opened['sheets'])
    assert snapshot(sample) == before
    second.write_bytes(second.read_bytes() + b'\n')
    assert reader.pcb_context()['status'] == 'stale'
    for field in ('title', 'uuid', 'schematic_uuid'):
        wrong = deepcopy(doc)
        wrong['profile']['sheets'][new_key][field] = 'different'
        assert bind(wrong)['status'] == 'unavailable'
        assert reader.pcb_context()['status'] == 'unbound'
    for mode in ['packed', None]:
        assert bind(dict(doc, format=mode))['status'] == 'unavailable'
    implicit = dict(doc)
    del implicit['format']
    assert bind(implicit)['status'] == 'unavailable'
    second.write_bytes(page.read_bytes())
    assert bind(doc)['status'] == 'unavailable'
    second.unlink()
    assert bind(doc)['status'] == 'unavailable'
    print('PASS multi-sheet membership, partial scope, stale, extra, wrong, duplicate and missing page')


def bulk():
    sample = board()
    line = dict(net='V', layer=1, width=2, points=[[20, 110], [100, 110]])
    def proposal(lines, through=()):
        return dict(label='batch', routes=dict(lines=lines, through=list(through)))
    def measure(*items):
        return compare_candidates(sample, dict(candidates=list(items), project_sha256=sample['source_sha256'],
                                              pcb_sha256=sample['pcbSha256']))['candidates']
    cross = dict(line, net='M', points=[[51, 95], [51, 130]])
    rows = [line] + [dict(line, layer=2)] * 15 + [cross]
    one, two = measure(proposal(rows), dict(proposal(rows[::-1]), label='reverse'))
    for result in (one, two):
        assert result['routing']['warningCount'] == 1
        hit = result['routing']['warningExamples'][0]
        assert {hit['first'], hit['second']} == {'lines[0]', 'lines[16]'} and hit['gapMil'] == -2
    assert measure(proposal([line]*512))[0]['status'] == 'geometry_only'
    via = dict(net='V', at=[34, 150], diameter=20, hole_diameter=10)
    assert measure(proposal([], [via]*128))[0]['routing']['addedThrough'] == 128
    for q in (proposal([line]*513), proposal([], [via]*129)):
        try:
            measure(q)
        except ValueError:
            continue
        raise AssertionError('unbounded input')
    try:
        Routes(pcb_sha256=sample['pcbSha256'], lines=rows)
    except ValueError:
        pass
    else:
        raise AssertionError('legacy detail limit changed')
    long_line = dict(line, points=[[i, 140] for i in range(64)])
    assert measure(proposal([long_line]*33))[0]['status'] == 'unavailable'
    sample['objects'].extend(dict(sample['objects'][-1], id=str(i), start=[30,100], end=[30,120])
                             for i in range(520))
    contacts = measure(proposal([line]))[0]['otherContactChanges']
    assert contacts['counts']['added'] == 520 and len(contacts['examples']) == 8
    print('PASS cross-boundary collision, reversal, layer isolation, caps, work budget and 520 contacts')


def vias():
    ctx = dict(unit='mm', minRadius=10, defRadius=12, maxRadius=20, minInner=6, defInner=8, maxInner=12)
    rule = dict(ruleType='RADIUS', ruleState='DEFAULT', ruleName='viaSize', ruleContext=ctx)
    data = dict(board(), units='mil', identity=dict(savedEditorVersion='4.1.128'), netClasses=[],
                ruleSelectors=[], rules=[rule])
    via = dict(net='V', at=[60,100], diameter=20, hole_diameter=12)
    def screen(*items):
        return route_preview(data, dict(through=list(items), pcb_sha256=data['pcbSha256']))['viaSizeScreen']
    result = screen(via, dict(via, hole_diameter=10), dict(via, diameter=42),
                    dict(via, diameter=40, hole_diameter=24), dict(via, hole_diameter=None))
    assert result['flaggedCount']==2 and result['unchecked']==1
    assert [r['issues'][0]['field'] for r in result['examples']]==['innerMil','outerMil']
    for override in [dict(rules=[]), dict(rules=[rule,rule]), dict(ruleSelectors=[{}]),
                     dict(identity={}), dict(netClasses=[{}]), dict(copperLayers=[1,2,3]),
                     dict(objects=[dict(kind='constraint')])]:
        check = size_screen(dict(data, **override))
        assert check['status']=='unknown' and 'flaggedCount' not in check
    for override in [dict(minInner=True), dict(unit='unknown'), dict(minRadius=13), dict(extra=True)]:
        data['rules'] = [dict(rule, ruleContext=dict(ctx, **override))]
        assert screen(via)['status']=='unknown'
    print('PASS inner and outer bounds, missing drill, ambiguous, unknown units and overrides')


def locating_holes():
    fill = dict(path=[['CIRCLE', 3, 4, 3]], fillStyle='SOLID', isBridgingCopper=False)
    for side in (1, 2):
        data = board()
        part = data['objects'][4]
        part.update(layer=side, xMm=60*.0254, yMm=-70*.0254)
        hole = footprint_hole('C', part, 'q', fill)
        assert abs(hole['x']-63)<1e-9 and abs(hole['y']-(74 if side==1 else 66))<1e-9
        data['objects'].append(hole)
        for angle in (0, 90):
            moved, report = project_board(data, dict(moves=[dict(ref='C', dx=2, dy=-3, rotation_deg=angle)]))
            located = moved['objects'][-1]
            x,y = (65,71 if side==1 else 63) if not angle else (58 if side==1 else 66,70)
            assert abs(located['x']-x)<1e-9 and abs(located['y']-y)<1e-9
            assert abs(located['bbox'][0]-x+3)<1e-9 and report['positions'][0]['nearestHoleMil'] is None
    unknown = footprint_hole('C', part, 's', dict(fill, path=[['R',0,0,4,9,0,0]]))
    data['objects'][-1] = unknown
    assert track_screen(data)['status']=='unknown' and track_screen(data)['uncheckedHoles']==1
    data['objects'].append(dict(kind='hole', id='standalone', holeShape='round', plated=False,
                                x=60, y=55, holeDiameter=6, net=None, layer=12, bbox=[57,52,63,58]))
    saved = deepcopy(data)
    result = track_screen(data)
    assert result['status']=='partial' and result['pairs']==3 and result['uncheckedExamples']==['C:s']
    top, bottom = result['layers']
    assert top['contactCount']==1 and top['nearest']['gapMil']==0 and top['belowScreenCount'] is None
    assert bottom['nearest'] is None and bottom['segments']==0
    assert track_screen(data,0)['layers'][0]['belowScreenCount']==0
    route = dict(pcb_sha256=data['pcbSha256'],screen_mil=200,lines=[
        dict(net='M', layer=2, width=4, points=[[52,55],[60,55],[80,55]]),
        dict(net='V', layer=2, width=4, points=[[68,55],[80,55]])])
    def check(limit):
        return route_preview(data,route,npth_track_mil=limit)['npthTrackScreen']['layers'][1]
    assert check(None)['belowScreenCount'] is None and check(3)['belowScreenCount']==2
    assert check(3.01)['belowScreenCount']==3 and check(3)['nearest']['gapMil']==-5
    assert check(3)['contactCount']==2 and data==saved
    print('PASS NPTH mirror, rotation, movement, unknown cutouts, through, tangent, ends and separate screen')


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        sheets(Path(tmp))
    bulk()
    vias()
    locating_holes()
