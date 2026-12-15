"""X1 C.9 board-specific solder-mask, drill and reference-plane checks."""
from collections import Counter
from copy import deepcopy
from zipfile import ZipFile

import numpy as np
from shapely import distance
from shapely.geometry import LineString, Point

from audit_c import fills
from c7_audit import compare_gaps, outer_gaps, snapshot
from c22 import drills
from ground_audit import compare_areas, measure
from package_rules import ground_path
from paste_via import mask_openings, openings, scan
from verify import active, require
from x1 import NAME, OUT, load

RETURNS = {'C1': 1., 'C4': 1.1, 'C5': 1.1}
SIDES = {'top': 'Gerber_TopSolderMaskLayer.GTS', 'bottom': 'Gerber_BottomSolderMaskLayer.GBS'}


def copper_screen(items, holes):
    # Only straight tracks and through vias. Footprints and poured copper need separate checks.
    layers = sorted(d['layerId'] for k, d in items if k == 'LAYER' and d['use'] and
                    d['layerType'] in ('TOP', 'BOTTOM', 'SIGNAL'))
    require(layers == [1, 2, 15, 16], 'expected four enabled copper layers')
    template, = [d['name'] for k, d in items if k == 'RULE_TEMPLATE']
    rows = [d for k, d in items if k == 'LINE']
    centres = np.array([LineString([(round(d[p+'X']*.0254, 5), -round(d[p+'Y']*.0254, 5))
                                    for p in ('start', 'end')]) for d in rows])
    widths = np.array([round(d['width']*.0254, 5) for d in rows])
    nets = np.array([d['netName'] for d in rows])
    levels = np.array([d['layerId'] for d in rows])
    vias = np.array([Point(xy) for xy in holes])
    via_nets = np.array(list(holes.values()))
    i, j = np.triu_indices(len(vias), 1)
    drill = distance(vias[i], vias[j]) - .30
    ring = drill[via_nets[i] != via_nets[j]] - .22
    i, j = np.where(via_nets[:, None] != nets)
    via_line = distance(vias[i], centres[j]) - .26 - widths[j]/2
    i, j = np.where(np.triu((nets[:, None] != nets) & (levels[:, None] == levels), 1))
    gaps = distance(centres[i], centres[j]) - (widths[i] + widths[j])/2
    return dict(enabledCopperIds=layers, ruleTemplate=template, trackCount=len(rows),
                minWidthMm=float(widths.min()), minTraceGapMm=float(gaps.min()),
                minViaDrillGapMm=float(drill.min()), minForeignRingGapMm=float(ring.min()),
                minForeignViaTraceMm=float(via_line.min()))


def clearances(holes, masks, paste, *, radii=None):
    require(holes and masks.keys() == SIDES.keys() and all(masks.values()) and paste, 'missing openings')
    if radii is None:
        radii = {xy: (.15, .26) for xy in holes}
    points = [Point(xy) for xy in holes]
    rows = {xy: dict(drillToPasteMm=float(distance(p, paste).min()) - radii[xy][0])
            for xy, p in zip(holes, points, strict=True)}
    for side, shapes in masks.items():
        cores, opening_radii = zip(*shapes)
        for xy, p in zip(holes, points, strict=True):
            edge = float((distance(p, cores) - opening_radii).min())
            drill, ring = radii[xy]
            rows[xy][side] = dict(drillMm=edge - drill, ringMm=edge - ring)
    return rows


def check_clearances(rows, targets, *, baseline):
    require(len(targets) == 4 and len(set(targets)) == 4 and set(targets) <= rows.keys(), 'target vias')
    sides = {}
    for side in SIDES:
        minimum = min(row[side]['ringMm'] for row in rows.values())
        touches = {xy for xy, row in rows.items() if row[side]['ringMm'] <= 0}
        require(touches == (set(targets) if baseline and side == 'top' else set()), side + ' ring overlap')
        require(all(row[side]['drillMm'] > 0 for row in rows.values()), side + ' drill overlap')
        if not baseline:
            require(all(rows[xy][side]['ringMm'] >= .025 for xy in targets), side + ' target mask gap')
        sides[side] = dict(ringsTouching=len(touches), minRingMm=minimum, minDrillMm=minimum + .11,
                           drillBelow035=sum(r[side]['drillMm'] < .35 for r in rows.values()))
    if not baseline:
        require(all(rows[xy]['drillToPasteMm'] >= .18 for xy in targets), 'target paste gap')
    return sides


def inspect(folder, plan_vias, *, baseline):
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    holes = {}
    for kind, d in items:
        if kind != 'VIA':
            continue
        xy = round(d['centerX']*.0254, 5), round(-d['centerY']*.0254, 5)
        require(xy not in holes and round(d['viaDiameter']*.0254, 5) == .52 and
                round(d['holeDiameter']*.0254, 5) == .30, 'unexpected via')
        holes[xy] = d['netName']
    require(len(holes) == 208 and drills(folder) == Counter((*xy, .30) for xy in holes), 'drill data')
    require(not scan(folder/'Gerber.zip')['hits'], 'paste overlap')
    with ZipFile(folder/'Gerber.zip') as z:
        top, gnd = fills(z, 'TopLayer.GTL'), fills(z, 'InnerLayer1.G1')
        masks = {k: list(mask_openings(z.read(name).decode())) for k, name in SIDES.items()}
        paste = [s for _, s in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode())]
    counts = {k: len(v) for k, v in masks.items()}
    require(counts == {'top': 360, 'bottom': 37} and len(paste) == 326, 'aperture count')
    targets = [(x, y) for _, x, y in plan_vias]
    require([holes.get(xy) for xy in targets] == ['GND'] * 3 + ['VCC_3V3'], 'target nets')
    rows = clearances(holes, masks, paste)
    sides = check_clearances(rows, targets, baseline=baseline)
    selected = {ref: dict(xy=list(xy), **rows[xy]) for ref, xy in zip((*RETURNS, 'U5'), targets, strict=True)}
    parts = load(folder/'board.json')
    ground = [Point(p) for p, net in holes.items() if net == 'GND']
    for ref, limit in RETURNS.items():
        pad, = [Point(x*.0254, -y*.0254) for pin, n, x, y, *_ in parts[ref]['pads'] if pin == '2' and n == 'GND']
        path = ground_path(pad, ground, top, gnd)
        require(path['xy'] == selected[ref]['xy'] and path['straight'] and path['on_plane'] and
                0 < path['via'] <= limit, ref + ' ground return')
        selected[ref]['padToViaMm'] = path['via']
    signature = {side: Counter((s.normalize().wkb, r) for s, r in shapes) for side, shapes in masks.items()}
    report = dict(vias=len(holes), masks=counts, paste=len(paste), sides=sides, targets=selected,
                  copper=copper_screen(items, holes))
    if not baseline:
        # The published plugging condition does not define the CAM measurement edges.
        report['plugReview'] = sorted([r[side]['drillMm'], side, *xy, holes[xy]]
                                      for xy, r in rows.items() for side in SIDES if r[side]['drillMm'] < .35)
    return report, signature


def check_metrics(previous, current, targets):
    expected = deepcopy({k: previous[k] for k in ('critical', 'packages', 'usbVoidsMm2', 'adc', 'd3')})
    for ref in RETURNS:
        via = round(targets[ref]['padToViaMm'], 3)
        expected['packages']['pairs'][ref]['via'] = via
        if ref in ('C4', 'C5'):
            expected['critical']['buck']['returns'][ref]['viaMm'] = via
    require(expected == current, 'critical or bypass metrics changed')


def compare(base, plan):
    previous = load(base/'ground-result.json')
    before, old_masks = inspect(base, plan['oldVias'], baseline=True)
    after, new_masks = inspect(OUT, plan['newVias'], baseline=False)
    require(old_masks == new_masks, 'mask geometry changed')
    current = snapshot()
    check_metrics(previous, current, after['targets'])
    old, a = measure(base)
    new, b = measure(OUT, vdd_xy=plan['newVias'][-1][1:])
    require(old == previous['after'] and new['supplyL3SpanMm'] <= 1.70 and
            new == dict(old, supplyL3SpanMm=new['supplyL3SpanMm']), 'C.8 checks or VDD span')
    adjacent = compare_gaps(outer_gaps(base), outer_gaps(OUT), excluded=(), shifts={})
    full_width = compare_areas(a, b)
    require(adjacent['comparedNetLayers'] == full_width['comparedNetLayers'] == 107, 'reference coverage')
    return dict(**current, before=before, after=after, adjacent=adjacent, fullWidth=full_width,
                ground=new, oldSupplyL3SpanMm=old['supplyL3SpanMm'])
