"""Measure package-local windows and bypass pairs on the X1 top side, in mm."""
import math

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, box


def window(part, footprint, bounds):
    if part['footprint'] != footprint or part['a'] % 90:
        raise ValueError('unexpected footprint or non-orthogonal placement')
    # Native positions are in mil with Y up. The board report is in mm with Y down.
    shape = rotate(box(*bounds), -part['a'], origin=(0, 0))
    return translate(shape, part['x'] * .0254, -part['y'] * .0254)


def via_intrusions(zone, holes):
    return [(net, point) for net, point, radius in holes if point.distance(zone) < radius]


def bypass(pads, supply, ground, target, gnd_vias, top, inner):
    # Pad positions already include part rotation. Net and pin bindings come from the board.
    net, feed = pads[supply]
    gnd, ret = pads[ground]
    if not net or net == 'GND' or net != pads[target][0] or gnd != 'GND':
        raise ValueError(supply + ' pad net')
    if not gnd_vias or any(layer is None or layer.is_empty for layer in (top, inner)):
        raise ValueError('missing ground vias or reference copper')
    via = min(gnd_vias, key=lambda p: (ret.distance(p), p.x, p.y))
    line = LineString([ret, via]) if ret != via else ret
    return dict(feed=feed.distance(pads[target][1]), via=ret.distance(via),
                straight=top.covers(line), on_plane=inner.covers(via))


def within_limits(result, max_feed, max_via):
    if not all(math.isfinite(d) and d > 0 for d in (max_feed, max_via)):
        raise ValueError('invalid bypass limits')
    return (result['feed'] <= max_feed and result['via'] <= max_via and
            result['straight'] and result['on_plane'])
