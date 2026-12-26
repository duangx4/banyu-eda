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
        vias=[via('v3', 240, 110), via('v1', 90, 40), via('v2', 200, 80)]),
    'fan': dict(
        pads=[pad('P2', 30, 120), pad('C9', 160, 40), pad('C6', 210, 120),
              pad('L7', 130, 200), pad('D2', 280, 180, 'G')],
        lines=[line('a4', [130, 120], [160, 80], 8.5),
               line('a2', [210, 120], [130, 120], 11),
               line('a7', [160, 40], [160, 80], 8.5),
               line('a9', [130, 120], [30, 120], 12),
               line('a3', [130, 120], [130, 200], 6)], vias=[]),
    'bypass': dict(
        pads=[pad('U4', 40, 60), pad('R5', 280, 60), pad('C8', 90, 170),
              pad('J8', 220, 170), pad('L4', 275, 205, 'G')],
        lines=[line('b3', [90, 170], [220, 170], 13),
               line('b7', [40, 60], [90, 60], 10),
               line('b2', [220, 60], [90, 60], 7, 2),
               line('b9', [220, 60], [220, 170], 9),
               line('b1', [280, 60], [220, 60], 10),
               line('b5', [90, 170], [90, 60], 9)],
        vias=[via('x8', 220, 60), via('x4', 90, 60)]),
    'islands': dict(
        pads=[pad('R3', 30, 100), pad('R4', 240, 100), pad('T3', 120, 30),
              pad('D8', 120, 210), pad('C3', 300, 180)],
        lines=[line('m8', [240, 100], [150, 100], 6.5),
               line('m3', [120, 210], [120, 30], 12),
               line('m7', [150, 100], [30, 100], 9),
               line('m4', [300, 180], [240, 100], 6.5)], vias=[]),
    'weave': dict(
        pads=[pad('J6', 20, 50), pad('T5', 140, 120), pad('C2', 300, 190),
              pad('R7', 250, 40), pad('U6', 70, 170)],
        lines=[line('n4', [250, 190], [300, 190], 12),
               line('n8', [70, 50], [100, 90], 8, 2),
               line('n1', [250, 40], [250, 190], 11),
               line('n5', [100, 90], [140, 120], 9),
               line('n3', [70, 170], [70, 50], 5),
               line('n9', [70, 50], [20, 50], 12),
               line('n2', [250, 190], [210, 160], 8, 2),
               line('n6', [210, 160], [180, 120], 10, 2),
               line('n7', [180, 120], [140, 120], 11)],
        vias=[via('z3', 180, 120), via('z1', 70, 50), via('z4', 250, 190), via('z2', 100, 90)])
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
        ('R6', 'L2', 'k5 v2 k4 v3 k3', 210, 2, 9, 'k4')],
    'fan': [
        ('C9', 'P2', 'a7 a4 a9', 190, 0, 8.5, 'a7 a4'),
        ('P2', 'C6', 'a9 a2', 180, 0, 11, 'a2'),
        ('C6', 'L7', 'a2 a3', 160, 0, 6, 'a3'),
        ('D2', 'C9', 'different_nets', None, None, None, '')],
    # The 130 mil bottom shortcut beats the 350 mil top detour.
    'bypass': [
        ('U4', 'R5', 'b7 x4 b2 x8 b1', 240, 2, 7, 'b2'),
        ('R5', 'J8', 'b1 b9', 170, 0, 9, 'b9'),
        ('J8', 'C8', 'b3', 130, 0, 13, 'b3'),
        ('L4', 'U4', 'different_nets', None, None, None, '')],
    # Crossing interiors at (120, 100) are not endpoints. No electrical inference.
    'islands': [
        ('T3', 'R3', 'no_supported_chain', None, None, None, ''),
        ('C3', 'R3', 'm4 m8 m7', 310, 0, 6.5, 'm4 m8'),
        ('D8', 'T3', 'm3', 180, 0, 12, 'm3'),
        ('R4', 'D8', 'no_supported_chain', None, None, None, '')],
    'weave': [
        ('C2', 'J6', 'n4 z4 n2 n6 z3 n7 n5 z2 n8 z1 n9', 340, 4, 8, 'n2 n8'),
        ('T5', 'U6', 'n5 z2 n8 z1 n3', 220, 2, 5, 'n3'),
        ('R7', 'C2', 'n1 n4', 200, 0, 11, 'n1'),
        ('J6', 'T5', 'n9 z1 n8 z2 n5', 150, 2, 8, 'n8')]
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
