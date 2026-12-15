"""X1 C.8 checks on the native board, top apertures, via drills and reference pours."""
from collections import Counter, defaultdict
from zipfile import ZipFile

from shapely.geometry import LineString, Point
from shapely.ops import linemerge, unary_union

from audit_c import fills
from board_check import copper
from c22 import drills
from package_rules import ground_path, window
from paste_via import mask_openings, openings
from verify import active, require
from x1 import NAME, load


def width_gaps(items, vias, planes, escape_mm=.65):
    """Project the entire trace width, including rounded bends, outside own via escapes."""
    traces = defaultdict(list)
    for kind, d in items:
        if kind == 'LINE' and d['layerId'] in planes:
            points = [(round(d[k+'X']*.0254, 5), -round(d[k+'Y']*.0254, 5)) for k in ('start', 'end')]
            traces[d['netName'], d['layerId']].append(LineString(points).buffer(round(d['width']*.0254, 5)/2))
    gaps = {}
    for (net, layer), strokes in traces.items():
        own = unary_union([v.buffer(escape_mm) for v in vias.get(net, [])])
        gaps[net, layer] = unary_union(strokes).difference(planes[layer]).difference(own)
    return gaps


def compare_areas(old, new):
    require(old and old.keys() == new.keys(), 'missing trace width group')
    changes = []
    for net, layer in sorted(old):
        a, b = old[net, layer], new[net, layer]
        # A shift can expose fresh copper even if the total uncovered area shrinks.
        require(b.difference(a).area < 1e-10, f'{net} layer {layer} newly uncovered trace area')
        if abs(a.area - b.area) >= 1e-10:
            changes.append(dict(net=net, layer=layer, beforeMm2=round(a.area, 8), afterMm2=round(b.area, 8)))
    return dict(comparedNetLayers=len(old), changed=changes)


def crystal_clearance(part, rings, extra):
    # Maximum outline adds 0.075 per side. Assembly shift, when used, is an X1 assumption.
    x, y = 1.60 + extra, .75 + extra
    zone = window(part, 'CRYSTAL-SMD_L3.2-W1.5-1', (-x, -y, x, y))
    return min(p.distance(zone) - radius for p, radius in rings)


def clock_metrics(traces, vias, widths, gaps):
    key = 'IMU_SCK', 2
    clock = unary_union(traces[key])
    require(widths[key[0]] == {.14} and len(vias[key[0]]) == 2, 'clock width or via count')
    # Use the maximum width of each neighbouring network for a conservative trace bound.
    edge = min((clock.distance(r) - .07 - max(widths[n])/2, n)
               for (n, l), lines in traces.items() if l == 2 and n != key[0] for r in lines)
    via_gap = min(clock.distance(v) - .07 - .26 for n, holes in vias.items() if n != key[0] for v in holes)
    return dict(bottomMm=clock.length, uncoveredMm2=gaps[key].area, nearestTrace=edge[1],
                traceGapMm=edge[0], viaGapMm=via_gap)


def opening_clearances(hole, paste, mask):
    opening = min(hole.distance(core) - radius for core, radius in mask)
    return dict(drillToPasteMm=min(hole.distance(p) for p in paste) - .15,
                drillToMaskMm=opening - .15, ringToMaskMm=opening - .26)


def measure(folder, *, vdd_xy=(38.65, 23.65)):
    parts = load(folder / 'board.json')
    pads = {ref+'.'+pin: (net, Point(x*.0254, -y*.0254)) for ref, part in parts.items()
            for pin, net, x, y, *_ in part['pads']}
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    vias, traces, widths = copper(load(folder/'verification.json'), items)
    rings = [(Point(d['centerX']*.0254, -d['centerY']*.0254), d['viaDiameter']*.0127)
             for kind, d in items if kind == 'VIA']
    require(all(round(r, 5) == .26 for _, r in rings), 'unexpected annulus diameter')
    require(drills(folder) == Counter((round(p.x, 5), round(p.y, 5), .30) for p, _ in rings),
            'native and exported drills differ')
    with ZipFile(folder/'Gerber.zip') as z:
        top = fills(z, 'TopLayer.GTL')
        planes = {i: fills(z, f'InnerLayer{i}.G{i}') for i in (1, 2)}
        paste = [shape for _, shape in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode())]
        mask = list(mask_openings(z.read('Gerber_TopSolderMaskLayer.GTS').decode()))
    require(len(mask) == 360 and len(paste) == 326, 'incomplete mask or paste layer')
    returns = {}
    for ref in ('C16', 'C17', 'C22', 'C23'):
        net, pad = pads[ref+'.2']
        require(net == 'GND', ref + ' return pad')
        path = ground_path(pad, vias['GND'], top, planes[1])
        hole = Point(*(round(v, 5) for v in path['xy']))
        returns[ref] = dict(path, **opening_clearances(hole, paste, mask))
    # The closest hole to C17.2 may not be the stitching via being moved.
    stitch, = [p for p in vias['GND'] if p.distance(Point(25.25, 35.70)) < .20]
    stitch = Point(round(stitch.x, 5), round(stitch.y, 5))
    require(top.covers(stitch) and planes[1].covers(stitch), 'C17 stitching via loses ground')
    c17 = dict(xy=list(stitch.coords[0]), **opening_clearances(stitch, paste, mask))
    cap, vdd = Point(37.95, 25.1), Point(vdd_xy)
    feeds = linemerge(traces['VCC_3V3', 1])
    for pin, hole in [('C22.1', cap), ('U5.8', vdd)]:
        net, pad = pads[pin]
        require(net == 'VCC_3V3' and min(hole.distance(v) for v in vias[net]) < .00001 and
                any(r.distance(hole) < .00001 and r.distance(pad) < .02 for r in getattr(feeds, 'geoms', [feeds])),
                pin + ' supply feed')
    opening, = [s for s in paste if s.covers(pads['C22.1'][1])]
    require(planes[2].covers(LineString([cap, vdd])), 'C22 to U5.8 L3 feed')
    gaps = width_gaps(items, vias, planes)
    summary = dict(returns=returns, c17Stitch=c17, c22PowerDrillToPasteMm=cap.distance(opening) - .15,
                   supplyL3SpanMm=cap.distance(vdd), clock=clock_metrics(traces, vias, widths, gaps),
                   y2RingGapMm={name: crystal_clearance(parts['Y2'], rings, size) for name, size in
                                [('nominal', 0.), ('maximum', .075), ('shifted', .175)]})
    return summary, gaps


def validate(before, after, plan):
    old, new = before['returns'], after['returns']
    require(old['C22']['same_region'] and old['C22']['gap'] > 0, 'unexpected baseline return')
    require(before['y2RingGapMm']['nominal'] < 0 < after['y2RingGapMm']['shifted'], 'Y2 clearance')
    for ref, limit in [('C16', .95), ('C17', .95), ('C22', 1.05)]:
        row = new[ref]
        require(row['straight'] and row['on_plane'] and 0 < row['via'] <= limit, ref + ' ground path')
    targets = {'C16': new['C16'], 'C22': new['C22'], 'C17': after['c17Stitch']}
    for (ref, row), via in zip(targets.items(), plan['newVias'], strict=True):
        require(via[0] == 'GND' and Point(row['xy']).distance(Point(via[1:])) < .00001, ref + ' wrong hole')
        require(row['drillToPasteMm'] >= .25 and row['ringToMaskMm'] > 0, ref + ' opening clearance')
    require(new['C17']['drillToPasteMm'] >= .25 and new['C17']['ringToMaskMm'] > 0, 'C17 nearest via')
    require(old['C23'] == new['C23'], 'adjacent return changed')
    require(abs(after['c22PowerDrillToPasteMm'] - .32) < .00001, 'C.1 power drill clearance')
    clock = after['clock']
    require(clock['uncoveredMm2'] == 0 and clock['bottomMm'] <= before['clock']['bottomMm'] + .30,
            'clock reference or length')
    require(min(clock['traceGapMm'], clock['viaGapMm']) >= .15, 'clock clearance')
