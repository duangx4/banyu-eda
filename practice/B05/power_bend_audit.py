"""Measure the X1 C1 bypass and the dedicated U4.6 sense trace on saved boards."""
from zipfile import ZipFile

from shapely.geometry import LineString, Point, box
from shapely.ops import linemerge

from audit_c import fills
from bend_audit import clock_summary, reference_checks
from board_check import copper
from critical_paths import measure
from rev_c11 import TEE, USB, VOS
from verify import active, require
from x1 import NAME, OUT, load


def check_sense(segments, pads):
    sense = linemerge(segments)
    require(sense.geom_type == 'LineString' and sense.is_simple and not sense.is_ring,
            'broken or branched VOS trace')
    for ref in ('U4.6', 'C4.1'):
        net, point = pads[ref]
        require(net == VOS and point.distance(sense.boundary) < .005, ref + ' sense endpoint')
    return sense


def check_tee(lines):
    ends = []
    for net, width, line in lines:
        if net == USB and Point(TEE).intersects(line):
            require(width == .30 and TEE in line.coords, 'USB branch width or tap')
            ends.extend(p for p in line.coords if p != TEE)
    require(sorted(ends) == [(18.45, 4.2), (19.05, 2.94894), (20., 4.2)], 'USB tee arms')


def metrics(folder, *, updated):
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    parts = load(folder/'board.json')
    pads = {r+'.'+pin: (net, Point(x*.0254, -y*.0254)) for r, part in parts.items()
            for pin, net, x, y, *_ in part['pads']}
    vias, traces, widths = copper(load(folder/'verification.json'), items)
    with ZipFile(folder/'Gerber.zip') as z:
        planes = {n: fills(z, f'InnerLayer{n}.G{n}') for n in (1, 2)}
    usb = measure(USB, 'U3.6', 'C1.1', pads, traces, vias, planes)
    require(usb['vias'] == 0 and set(usb['layers_mm']) == {1} and 'loop' not in usb, 'USB bypass route')
    lines = [(d['netName'], round(d['width']*.0254, 5),
              LineString([(round(d[k+'X']*.0254, 5), -round(d[k+'Y']*.0254, 5)) for k in ('start', 'end')]))
             for kind, d in items if kind == 'LINE' and d['layerId'] == 1]
    if updated:
        check_tee(lines)
        require(widths[USB] == {.30, .48}, 'USB supply width')
    local = box(18, 2.5, 19.1, 4.45)
    gap = min(line.intersection(local).distance(v) - w/2 - .26 for net, w, line in lines
              if net == USB and local.intersects(line) for v in vias['EXT_5V'])
    segments = [line for net, w, line in lines if net == VOS and w == .17]
    sense = check_sense(segments, pads)
    _, net, x, y, angle, shape, *_ = next(row for row in parts['C4']['pads'] if row[0] == '2')
    require(net == 'GND' and angle == 0 and shape[0] == 'RECT', 'C4.2 shape')
    dx, dy = shape[1]*.0127, shape[2]*.0127
    pad = box(x*.0254-dx, -y*.0254-dy, x*.0254+dx, -y*.0254+dy)
    # The closest approach of the complete VOS trace is on the unchanged U4 side.
    entry = linemerge([s for s in segments if s.bounds[2] <= 11.8])
    require(entry.boundary.equals(Point(11.8, 5.25).union(Point(9.35, 6.65))), 'C4 entry path')
    sw = min(sense.distance(line) - .085 - w/2 for net, w, line in lines if net == 'BUCK_SW')
    return dict(bypassMm=usb['mm'], bypassGapMm=usb['outer_gap_mm'], extRingGapMm=gap,
                senseMm=sense.length, switchGapMm=sw, groundPadGapMm=sense.distance(pad) - .085,
                entryPadGapMm=entry.distance(pad) - .085, senseGapMm2=sense.buffer(.085).difference(planes[1]).area)


def validate(before, after):
    require(after['bypassMm'] < before['bypassMm'] and after['senseMm'] < before['senseMm'], 'path length')
    require(after['entryPadGapMm'] >= .30, 'C4 entry clearance')
    for key in ('extRingGapMm', 'groundPadGapMm', 'switchGapMm'):
        require(after[key] >= before[key], 'clearance decreased: ' + key)
    require(after['bypassGapMm'] <= before['bypassGapMm'] and after['senseGapMm2'] == 0, 'local L2 gap')


def compare(base):
    previous = load(base/'bend-result.json')
    before, after = metrics(base, updated=False), metrics(OUT, updated=True)
    validate(before, after)
    result, _, (gaps, widths) = reference_checks(base, previous, previous['mask'], -1, allow_wider_via_gap=True)
    clock = clock_summary(OUT)
    clock.update(topUncoveredMm=gaps['IMU_SCK', 1].length, topUncoveredMm2=widths['IMU_SCK', 1].area)
    require(clock == dict(previous['after'], rightAngles=dict(inTopPaste=10, atVia=1), outsidePasteAndVias=[]),
            'unexpected clock or remaining right angles')
    return dict(**result, before=before, after=after, clock=clock)
