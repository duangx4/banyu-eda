"""Top paste vs through-via drills, EasyEDA Pro X1 export dialect (mm)."""
import argparse
import json
import math
import re
from collections import Counter
from hashlib import sha256
from zipfile import ZipFile

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree


def mask_openings(raw):
    """Return (core, radius) for mask flashes and conservative boxes for regions."""
    if '%FSLAX45Y45*%' not in raw or '%MOMM*%' not in raw or '%LPC' in raw:
        raise ValueError('expected positive metric 4.5 mask')
    tools = {}
    selected = None
    round_rect = False
    regions = re.findall(r'G36\*.*?G37\*', raw, re.S)
    if len(regions) != raw.count('G36*') or len(regions) != raw.count('G37*'):
        raise ValueError('incomplete mask region')
    for line in re.sub(r'G36\*.*?G37\*', '', raw, flags=re.S).splitlines():
        if not line or line.startswith('G04 ') or line in ('%FSLAX45Y45*%', '%MOMM*%', 'G75*', 'M02*'):
            continue
        if line.startswith('%AMRoundRect*'):
            # Pin the macro: its first argument is the diameter, followed by two corner centres.
            if sha256(line.encode()).hexdigest() != '7404b6c314efc2d7eddec469b83981ef6858be2502c5835886ff5768b270d32e':
                raise ValueError('unknown mask macro')
            round_rect = True
        elif m := re.fullmatch(r'%ADD(\d+)(C|R|O|RoundRect),([-\d.X]+)\*%', line):
            key, kind, args = m.groups()
            values = list(map(float, args.split('X')))
            if kind == 'C':
                d, = values
                w = h = 0.
            elif kind == 'RoundRect' and round_rect:
                d, x1, y1, x2, y2 = values
                if abs(x1) != abs(x2) or abs(y1) != abs(y2) or (x1 == x2) == (y1 == y2):
                    raise ValueError('unsupported corner centres')
                w, h = 2*abs(x1), 2*abs(y1)
            elif kind in ('O', 'R'):
                w, h = values
                d = min(w, h) if kind == 'O' else 0.
                w, h = w-d, h-d
            else:
                raise ValueError('unbound mask macro')
            if key in tools or min(w, h, d) < 0 or min(w, h)+d <= 0:
                raise ValueError('invalid mask aperture')
            tools[key] = w/2, h/2, d/2
        elif m := re.fullmatch(r'G54D(\d+)\*', line):
            selected = m[1]
        elif (m := re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D03\*', line)) and selected in tools:
            x, y = int(m[1])/1e5, -int(m[2])/1e5
            dx, dy, radius = tools[selected]
            if dx and dy:
                core = box(x-dx, y-dy, x+dx, y+dy)
            elif dx or dy:
                core = LineString([(x-dx, y-dy), (x+dx, y+dy)])
            else:
                core = Point(x, y)
            yield core, radius
        else:
            raise ValueError('unsupported mask command: ' + line)
    for region in regions:
        # Bound arcs by the whole circle. Keep the supplied end point for the next arc.
        points = []
        for row in region.splitlines()[1:-1]:
            m = re.fullmatch(r'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([12])\*', row)
            if not m or (m[6] == '2') != (not points) or (m[1] == '1') != (m[4] is None):
                raise ValueError('unsupported mask contour')
            x, y = int(m[2]), int(m[3])
            if m[4] is not None:
                if not points:
                    raise ValueError('arc without start point')
                dx, dy = int(m[4]), int(m[5])
                cx, cy = points[-1][0]+dx, points[-1][1]+dy
                radius = max(math.hypot(dx, dy), math.hypot(x-cx, y-cy))
                points.extend([(cx-radius, cy-radius), (cx+radius, cy+radius)])
            points.append((x, y))
        if len(points) < 4 or points[0] != points[-1]:
            raise ValueError('open mask contour')
        xs, ys = zip(*points)
        yield box(min(xs)/1e5, -max(ys)/1e5, max(xs)/1e5, -min(ys)/1e5), 0.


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
