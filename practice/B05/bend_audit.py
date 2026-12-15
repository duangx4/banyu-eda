"""Read the X1 clock fanout and classify right angles in the saved PCB."""
from collections import Counter
from zipfile import ZipFile

from shapely.geometry import LineString, Point
from shapely.ops import linemerge

from c7_audit import compare_gaps, outer_gaps, snapshot
from ground_audit import compare_areas, measure
from mask_audit import inspect
from paste_via import openings
from rev_c9 import PLAN as MASK_PLAN
from trace_angles import native_junctions, right_angle_bends
from verify import active, require
from x1 import NAME, OUT, load


def clock_summary(folder):
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    with ZipFile(folder/'Gerber.zip') as z:
        paste = [s for _, s in openings(z.read('Gerber_TopPasteMaskLayer.GTP').decode())]
    groups = Counter()
    exposed = []
    for hit in native_junctions(items, screen=right_angle_bends):
        point = Point(hit['xy_mm'])
        if hit['at_via']:
            groups['atVia'] += 1
        elif hit['layer'] == 1 and any(s.covers(point) for s in paste):
            groups['inTopPaste'] += 1
        else:
            exposed.append(hit)
    top, others = [], []
    total = 0.
    for kind, d in items:
        if kind != 'LINE':
            continue
        line = LineString([(round(d[k+'X']*.0254, 5), -round(d[k+'Y']*.0254, 5)) for k in ('start', 'end')])
        if d['netName'] == 'IMU_SCK':
            require(round(d['width']*.0254, 5) == .14, 'IMU clock width')
            total += line.length
            if d['layerId'] == 1:
                top.append(line)
        elif d['layerId'] == 1:
            others.append((line, round(d['width']*.0254, 5), d['netName']))
    start, end = Point(40.6, 25.4), Point(39.55, 26.35)
    fanout, = [s for s in linemerge(top).geoms if s.boundary.equals(start.union(end))]
    gap, neighbour = min((fanout.distance(other) - .07 - w/2, n) for other, w, n in others)
    return dict(fanoutMm=fanout.length, totalMm=total, traceGapMm=gap, nearest=neighbour,
                rightAngles=dict(groups), outsidePasteAndVias=exposed)


def reference_checks(base, previous, expected_mask, track_delta, *, allow_wider_via_gap=False):
    current = snapshot()
    require(current == {k: previous[k] for k in current}, 'critical path or bypass changed')
    vias = MASK_PLAN['newVias']
    old_mask, a = inspect(base, vias, baseline=False)
    new_mask, b = inspect(OUT, vias, baseline=False)
    require(old_mask == expected_mask and a == b, 'mask baseline or opening changed')
    copper = dict(old_mask['copper'], trackCount=old_mask['copper']['trackCount'] + track_delta)
    if allow_wider_via_gap:
        gap = new_mask['copper']['minForeignViaTraceMm']
        require(gap >= copper['minForeignViaTraceMm'], 'via to trace gap decreased')
        copper['minForeignViaTraceMm'] = gap
    require(new_mask == dict(old_mask, copper=copper), 'mask or copper regression')
    old, widths_a = measure(base, vdd_xy=vias[-1][1:])
    new, widths_b = measure(OUT, vdd_xy=vias[-1][1:])
    require(old == new == previous['ground'], 'ground, bottom clock or bypass changed')
    gaps_a, gaps_b = outer_gaps(base), outer_gaps(OUT)
    adjacent = compare_gaps(gaps_a, gaps_b, excluded=(), shifts={})
    full = compare_areas(widths_a, widths_b)
    require(adjacent['comparedNetLayers'] == full['comparedNetLayers'] == 107, 'reference coverage')
    result = dict(**current, adjacent=adjacent, fullWidth=full, ground=new, mask=new_mask)
    return result, (gaps_a, widths_a), (gaps_b, widths_b)


def compare(base):
    previous = load(base/'mask-result.json')
    before, after = clock_summary(base), clock_summary(OUT)
    require(after['fanoutMm'] < before['fanoutMm'] and after['traceGapMm'] >= before['traceGapMm'] - 1e-8,
            'clock length or edge clearance')
    result, (gaps_a, widths_a), (gaps_b, widths_b) = reference_checks(base, previous, previous['after'], -2)
    for row, gaps, widths in ((before, gaps_a, widths_a), (after, gaps_b, widths_b)):
        row.update(topUncoveredMm=gaps['IMU_SCK', 1].length, topUncoveredMm2=widths['IMU_SCK', 1].area)
    return dict(**result, before=before, after=after)
