"""Screen X1 same-layer, same-net line centres. This is not a copper-edge DFM test."""
from collections import defaultdict
from itertools import combinations, pairwise
import math

from shapely import get_parts
from shapely.geometry import LineString, Point
from shapely.ops import unary_union


def _junction_pairs(lines, vias):
    grouped = defaultdict(list)
    holes = {(net, round(x, 5), round(y, 5)) for net, x, y in vias}
    for net, layer, x, y, u, v, _ in lines:
        a, b = (round(x, 5), round(y, 5)), (round(u, 5), round(v, 5))
        if net and a != b:
            grouped[net, layer].append(LineString([a, b]))
    for (net, layer), segments in sorted(grouped.items()):
        rays = defaultdict(set)
        # Node crossings and branches ending mid-track, and dissolve retraced copper.
        for part in get_parts(unary_union(segments)):
            for a, b in pairwise(part.coords):
                heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                rays[a].add(round(heading, 5) % 360)
                rays[b].add(round(heading + 180, 5) % 360)
        for (x, y), directions in sorted(rays.items()):
            for a, b in combinations(sorted(directions), 2):
                angle = min(b - a, 360 - (b - a))
                xy = [round(x, 5), round(y, 5)]
                yield dict(net=net, layer=layer, xy_mm=xy, angle_deg=round(angle, 5),
                           rays_deg=[a, b], at_via=(net, *xy) in holes, arms=len(directions))


def acute_junctions(lines, vias):
    return [h for h in _junction_pairs(lines, vias) if 0 < h['angle_deg'] < 90 - 1e-5]


def right_angle_bends(lines, vias):
    # A tee or a crossing can have perpendicular arms without a two-segment corner.
    return [h for h in _junction_pairs(lines, vias) if h['arms'] == 2 and
            math.isclose(h['angle_deg'], 90., abs_tol=1e-5)]


def classify_bends(items, paste, nets=None):
    """Classify two-arm bends against the supplied paste layers in board mm."""
    excluded, exposed = defaultdict(int), []
    for hit in native_junctions(items, screen=right_angle_bends):
        if nets is not None and hit['net'] not in nets:
            continue
        layer = hit['layer']
        point = Point(hit['xy_mm'])
        if hit['at_via']:
            excluded['atVia'] += 1
        elif any(shape.covers(point) for shape in paste.get(layer, ())):
            excluded[{1: 'inTopPaste', 2: 'inBottomPaste'}[layer]] += 1
        else:
            exposed.append(hit)
    return dict(excluded), exposed


def introduced(before, after):
    def key(hit):
        return hit['net'], hit['layer'], *hit['xy_mm'], *hit['rays_deg'], hit['at_via'], hit['arms'] == 2
    old = {key(h) for h in before}
    return [h for h in after if key(h) not in old]


def compare_junctions(before, after):
    # X1 policy: fan-outs with three or more tracks may meet inside a pad.
    added = introduced(before, after)
    blocked = [h for h in added if h['at_via'] or h['arms'] == 2]
    return dict(before=before, after=after, blocked=blocked, review=[h for h in added if h not in blocked])


def native_junctions(items, *, screen=acute_junctions):
    lines, vias = [], []
    for kind, item in items:
        if kind == 'LINE':
            lines.append((item['netName'], item['layerId'], item['startX']*.0254, -item['startY']*.0254,
                          item['endX']*.0254, -item['endY']*.0254, item['width']*.0254))
        elif kind == 'VIA':
            vias.append((item['netName'], item['centerX']*.0254, -item['centerY']*.0254))
    return screen(lines, vias)
