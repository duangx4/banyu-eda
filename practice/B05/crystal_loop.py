"""X1-C.3 HSE load branch and local returns, in top-left millimetres."""
from itertools import pairwise
from zipfile import ZipFile

from shapely.geometry import LineString, Point

from audit_c import fills
from critical_paths import rounded
from verify import active, require
from x1 import OUT, PCB, load


def _path(width, *points):
    return [('HSE_OUT', 1, *a, *b, width) for a, b in pairwise(points)]


MOVES = {'C15': [30.15, 33.8, 270]}
REMOVE = _path(.20, (28.75, 30.85), (27.75, 31.85), (27.75, 33.25),
               (27.95, 33.45), (29.25, 33.45), (30.15, 34.35))
# The first 0.05 mm step inside Y1.3 centres the diagonal between Y1.2 and C10.2.
ADD = _path(.16, (28.75, 30.85), (28.75, 30.9), (29.8, 31.95),
            (29.8, 32.75), (30.15, 33.1))
OLD_VIAS = [('GND', 29.9, 32.7), ('GND', 28.75, 35.25)]
NEW_VIAS = [('GND', 28.75, 33.6), ('GND', 29.3, 34.5)]


def metrics(report):
    require(report['run'] == OUT.name, 'HSE report and local board differ')
    paths = report['main_paths']
    sections = {key: paths[name] for key, name in (
        ('in', 'HSE_IN U1.5-Y1.1'), ('out', 'HSE_OUT U1.6-Y1.3'),
        ('C14', 'HSE_IN Y1.1-C14.1'), ('C15', 'HSE_OUT Y1.3-C15.1'))}
    parts = load(OUT / 'final.json')['all']
    holes = [Point(d['centerX'] * .0254, -d['centerY'] * .0254)
             for kind, d in active(PCB, 'PCB') if kind == 'VIA' and d['netName'] == 'GND']
    with ZipFile(OUT / 'Gerber.zip') as z:
        top = fills(z, 'TopLayer.GTL')
        inner = fills(z, 'InnerLayer1.G1')
    returns = {}
    for ref in ('Y1', 'C15'):
        _, net, x, y, *_ = next(p for p in parts[ref]['pads'] if str(p[0]) == '2')
        require(net == 'GND', ref + '.2 return net')
        pad = Point(x * .0254, -y * .0254)
        via = min(holes, key=pad.distance)
        returns[ref] = dict(viaMm=list(via.coords[0]), distanceMm=pad.distance(via),
                            topContinuous=top.covers(LineString([pad, via])),
                            onGroundPlane=inner.covers(via))
    return rounded(dict(lengthMm={k: s['mm'] for k, s in sections.items()},
                        gapMm={k: s['outer_gap_mm'] for k, s in sections.items()},
                        topOnly=all(not s['vias'] and not s['off_path_vias'] and
                                    list(map(int, s['layers_mm'])) == [1] for s in sections.values()),
                        returns=returns))


def validate(before, after):
    require(after['topOnly'] and not any(after['gapMm'].values()), 'HSE layer or reference gap')
    old, new = before['lengthMm'], after['lengthMm']
    require(all(old[k] == new[k] for k in ('in', 'out', 'C14')), 'unexpected HSE route change')
    require(0 < new['C15'] < old['C15'] and new['C15'] <= 2.85, 'HSE load branch length')
    for ref, (_, x, y) in zip(('Y1', 'C15'), NEW_VIAS):
        result = after['returns'][ref]
        require(result['viaMm'] == [x, y] and result['topContinuous'] and result['onGroundPlane'],
                ref + ' ground via or copper coverage')
        require(0 < result['distanceMm'] < before['returns'][ref]['distanceMm'], ref + ' ground path')
