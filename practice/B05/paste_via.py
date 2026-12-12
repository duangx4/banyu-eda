"""Top paste vs through-via drills, EasyEDA Pro X1 export dialect (mm)."""
import argparse
import json
import re
from collections import Counter
from zipfile import ZipFile

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree


def openings(raw):
    if '%FSLAX45Y45*%' not in raw or '%MOMM*%' not in raw or '%LPC' in raw:
        raise ValueError('Expected positive 4.5 metric paste layer')
    tools = {key: (kind, float(w), float(h)) for key, kind, w, h in
             re.findall(r'%ADD(\d+)([RO]),([\d.]+)X([\d.]+)\*%', raw)}
    selected = None
    for line in raw.splitlines():
        if m := re.fullmatch(r'G54D(\d+)\*', line):
            selected = m[1]
        elif line.endswith('D03*'):
            m = re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D03\*', line)
            if not m or selected not in tools:
                raise ValueError('Unsupported flash: ' + line)
            x, y = int(m[1])/1e5, -int(m[2])/1e5
            kind, w, h = tools[selected]
            if kind == 'R':
                yield 'rect', box(x-w/2, y-h/2, x+w/2, y+h/2)
            else:
                dx, dy = max(0, w-h)/2, max(0, h-w)/2
                yield 'oval', LineString([(x-dx, y-dy), (x+dx, y+dy)]).buffer(min(w, h)/2)
    regions = re.findall(r'G36\*.*?G37\*', raw, re.S)
    if len(regions) != raw.count('G36*'):
        raise ValueError('Incomplete paste region')
    if regions:
        from review import plane
        for region in regions:
            yield 'region', plane('%FSLAX45Y45*%\n%MOMM*%\n' + region)


def holes(raw):
    if 'METRIC,LZ,0000.00000' not in raw or 'G90' not in raw:
        raise ValueError('Expected absolute metric drill data')
    tools = dict(re.findall(r'(T\d+)C([\d.]+)', raw))
    diameter = None
    for line in raw.splitlines():
        if line in tools:
            diameter = float(tools[line])
        elif line.startswith(('X', 'Y')):
            m = re.fullmatch(r'X(-?\d+\.\d+)Y(-?\d+\.\d+)', line)
            if not m or not diameter:
                raise ValueError('Unsupported drill: ' + line)
            yield Point(float(m[1]), -float(m[2])), diameter


def measure(paste, drill):
    apertures = list(openings(paste))
    drills = list(holes(drill))
    if not apertures or not drills:
        raise ValueError('Empty paste or via layer')
    tree = STRtree([shape for _, shape in apertures])
    hits = []
    for point, diameter in drills:
        radius = diameter / 2
        for i in tree.query(point, predicate='dwithin', distance=radius):
            kind, shape = apertures[i]
            # Signed clearance: the drill center may itself be inside the paste.
            distance = point.distance(shape.boundary)
            gap = (-distance if shape.contains(point) else distance) - radius
            if gap < -1e-6:
                hits.append(dict(kind=kind, via_mm=[point.x, point.y], diameter_mm=diameter,
                                 opening_mm=list(shape.bounds), clearance_mm=round(gap, 5)))
    return dict(apertures=dict(Counter(k for k, _ in apertures)), vias=len(drills), hits=hits)


def scan(path):
    with ZipFile(path) as z:
        return measure(z.read('Gerber_TopPasteMaskLayer.GTP').decode(),
                       z.read('Drill_PTH_Through_Via.DRL').decode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gerber')
    report = scan(parser.parse_args().gerber)
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report['hits'] else 0)
