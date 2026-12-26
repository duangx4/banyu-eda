"""Original endpoint graphs, independent labels and a minimal saved-record fixture writer."""
import json


def pad(ref, x, y, net='V'):
    return dict(name=ref + '.1', x=x, y=y, net=net, layer=1)


def line(name, start, end, width, layer=1):
    return dict(id=name, start=start, end=end, width=width, layer=layer, net='V')


def via(name, x, y):
    return dict(id=name, x=x, y=y, net='V', viaType='NORMAL', layer=12)


BOARDS = {
    'fork': dict(
        pads=[pad('J3', 40, 100), pad('U5', 240, 100), pad('C4', 140, 210),
              pad('T8', 100, 100), pad('R8', 40, 170, 'G')],
        lines=[line('e2', [240, 100], [240, 30], 12),
               line('e6', [140, 130], [100, 100], 7.5),
               line('e3', [240, 30], [100, 30], 12),
               line('e8', [140, 210], [140, 130], 5),
               line('e1', [240, 100], [200, 130], 7.5),
               line('e7', [100, 100], [40, 100], 10),
               line('e4', [100, 30], [100, 100], 12),
               line('e5', [140, 130], [200, 130], 9)], vias=[]),
    'bridge': dict(
        pads=[pad('U9', 30, 40), pad('L2', 300, 110), pad('T1', 230, 220),
              pad('D5', 120, 160), pad('R6', 200, 180)],
        lines=[line('k5', [200, 180], [200, 80], 10),
               line('k2', [120, 80], [120, 160], 4),
               line('k4', [240, 110], [200, 80], 9, 2),
               line('k8', [90, 40], [30, 40], 11),
               line('k6', [120, 80], [200, 80], 10, 2),
               line('k1', [230, 220], [200, 180], 6.5),
               line('k7', [120, 80], [90, 40], 10, 2),
               line('k3', [240, 110], [300, 110], 12)],
        vias=[via('v3', 240, 110), via('v1', 90, 40), via('v2', 200, 80)])
}

# start, end, ordered steps (or reason), length, changes, minimum width, narrowest IDs.
# The fork's upper detour costs 280 vs 160 from T8. D5 has no via at (120,80).
LABELS = {
    'fork': [
        ('J3', 'U5', 'e7 e6 e5 e1', 220, 0, 7.5, 'e6 e1'),
        ('U5', 'C4', 'e1 e5 e8', 190, 0, 5, 'e8'),
        ('T8', 'J3', 'e7', 60, 0, 10, 'e7'),
        ('C4', 'R8', 'different_nets', None, None, None, ''),
        ('U5', 'T8', 'e1 e5 e6', 160, 0, 7.5, 'e1 e6')],
    'bridge': [
        ('U9', 'L2', 'k8 v1 k7 k6 k4 v3 k3', 300, 2, 9, 'k4'),
        ('D5', 'U9', 'no_supported_chain', None, None, None, ''),
        ('L2', 'T1', 'k3 v3 k4 v2 k5 k1', 260, 2, 6.5, 'k1'),
        ('R6', 'U9', 'k5 v2 k6 k7 v1 k8', 290, 2, 10, 'k5 k6 k7'),
        ('R6', 'L2', 'k5 v2 k4 v3 k3', 210, 2, 9, 'k4')]
}


def exercise(name, threshold):
    pairs, gold = [], []
    for a, b, steps, length, changes, width, narrow in LABELS[name]:
        pairs.append(dict(start=a + '.1', end=b + '.1'))
        if width is None:
            status = 'different_nets' if steps == 'different_nets' else 'unknown'
            gold.append(dict(status=status, ids=[], length=None, changes=None, width=None,
                             narrow=[], reason=steps, decision='review'))
        else:
            gold.append(dict(status='chain_found', ids=steps.split(), length=length, changes=changes,
                             width=width, narrow=narrow.split(), reason='saved_centerlines',
                             decision='flag' if width < threshold else 'within'))
    return dict(board=BOARDS[name], pairs=pairs, thresholdMil=threshold), gold


def materialize(folder, board):
    """Only for the saved-record parser. No native project or user files required."""
    (folder / 'pcb').mkdir(parents=True)
    (folder / 'sch').mkdir()
    profile = dict(boards={'b': {}}, pcbs={'p': dict(uuid='p', title='Test', board='b')},
                   schematics={'s': dict(uuid='s', name='sch', board='b')},
                   sheets={'a': dict(uuid='a', title='Page', schematic_uuid='s')})
    (folder / 'Test.eprj3').write_bytes(json.dumps(dict(format='folder', profile=profile)).encode())
    (folder / 'sch/Page.esch2').write_bytes(b'{}')
    rows = []

    def add(kind, ident=None, **data):
        head = dict(type=kind, ticket=len(rows))
        if ident is not None:
            head['id'] = ident
        rows.append(json.dumps(head) + '||' + json.dumps(data) + '|\n')

    add('DOCHEAD', docType='FOOTPRINT', uuid='fp')
    add('META', 'META', title='Point')
    add('PAD', 'pad', num='1', centerX=0, centerY=0, layerId=1, padAngle=0,
        defaultPad=dict(padType='RECT', width=14, height=14))
    add('DOCHEAD', docType='PCB', uuid='p')
    for i, kind in enumerate(('TOP', 'BOTTOM'), 1):
        add('LAYER', json.dumps(['LAYER', i]), layerType=kind, layerName=kind, use=True)
    add('POLY', 'edge', layerId=11, path=[0, 0, 'L', 350, 0, 350, 260, 0, 260, 0, 0])
    for p in board['pads']:
        ref, number = p['name'].split('.')
        add('COMPONENT', ref, x=p['x'], y=p['y'], angle=0, layerId=p['layer'], locked=False)
        add('ATTR', ref + 'd', key='Designator', value=ref, parentId=ref)
        add('ATTR', ref + 'f', key='Footprint', value='fp', parentId=ref)
        add('PAD_NET', json.dumps(['PAD_NET', ref, number, 'pad']), padNet=p['net'])
    for t in board['lines']:
        add('LINE', t['id'], layerId=t['layer'], netName=t['net'], width=t['width'],
            startX=t['start'][0], startY=t['start'][1], endX=t['end'][0], endY=t['end'][1])
    for v in board['vias']:
        add('VIA', v['id'], layerId=v['layer'], netName=v['net'], viaType=v['viaType'],
            centerX=v['x'], centerY=v['y'], holeDiameter=6, viaDiameter=12)
    (folder / 'pcb/Test.epcb2').write_bytes(''.join(rows).encode())
