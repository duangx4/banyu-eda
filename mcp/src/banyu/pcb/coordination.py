"""Measure an arbitrary simultaneous proposal. No design selection or write authority."""
from .contacts import changes, geometry, iter_changes
from .via_limits import size_screen
from .npth import track_screen
from ..core.values import require
from itertools import chain, combinations
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt
import numpy as np
import shapely
from shapely.geometry import LineString, Point, box
from shapely.ops import nearest_points

Coord = Annotated[StrictFloat, Field(ge=-1e7, le=1e7)]
XY = tuple[Coord, Coord]
Size = Annotated[StrictFloat, Field(gt=0, le=1e6)]
Name = Annotated[str, Field(min_length=1, max_length=256)]


class ProposedLine(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    net: Name
    layer: StrictInt
    width: Size
    points: list[XY] = Field(min_length=2, max_length=64)


class ProposedVia(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    net: Name
    at: XY
    diameter: Size
    hole_diameter: Size | None = None


class RouteGeometry(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    lines: list[ProposedLine] = Field(default_factory=list, max_length=16)
    through: list[ProposedVia] = Field(default_factory=list, max_length=16)
    replace_trace_ids: list[Name] = Field(default_factory=list, max_length=64)


class Routes(RouteGeometry):
    pcb_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    screen_mil: Annotated[StrictFloat, Field(ge=0, le=1e6)] | None = None


def _track(points):
    if any(p == q for p, q in zip(points, points[1:])):
        raise ValueError('zero-length segment')
    return LineString(points)


def _gap(a, b, threshold):
    # For round joins and end caps the centreline separation minus both radii
    # is exact outside a collision. Negative values mean overlap, not depth.
    key, _, _, g, r = a
    other, _, _, h, s = b
    gap = g.distance(h) - r - s
    return dict(first=key, second=other, gapMil=gap,
                nearestMil=[list(p.coords[0]) for p in nearest_points(g, h)],
                belowScreen=None if threshold is None else gap < threshold)


def _chain(edges):
    """Strict endpoint graph. No inference from crossings, copper or nearby points."""
    graph = {}
    for a, b in edges:
        if a == b or b in graph.get(a, ()):
            raise ValueError('zero or duplicate edge')
        graph.setdefault(a, set()).add(b)
        graph.setdefault(b, set()).add(a)
    ends = {node for node, adj in graph.items() if len(adj) == 1}
    if len(ends) != 2 or any(len(adj) > 2 for adj in graph.values()):
        raise ValueError('expected one open chain')
    pending, seen = list(ends)[:1], set()
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(graph[node] - seen)
    if len(seen) != len(graph):
        raise ValueError('disconnected replacement')
    return ends


def _replacement(data, plan, original_board, candidates, *, compact=False):
    rows = data['objects']
    ids = set(plan.replace_trace_ids)
    if len(ids) != len(plan.replace_trace_ids):
        raise ValueError('repeated replacement ID')
    old = [o for o in rows if o.get('id') in ids]
    if len(old) != len(ids) or {o['id'] for o in old} != ids or any(
            o['kind'] != 'trace' or o.get('locked') is not False or o.get('grouped')
            for o in old):
        raise ValueError('missing or protected trace')
    nets = {o['net'] for o in old}
    if len(nets) != 1:
        raise ValueError('replace one net per preview')
    net, = nets
    original = [((o['layer'], tuple(o['start'])), (o['layer'], tuple(o['end']))) for o in old]
    ends = _chain(original)
    lines = [p for p in plan.lines if p.net == net]
    edges = [((p.layer, a), (p.layer, b)) for p in lines for a, b in zip(p.points, p.points[1:])]
    switches = []
    for via in plan.through:
        if via.net != net:
            continue
        hits = sorted({node for edge in edges for node in edge if node[1] == via.at})
        if len(hits) != 2:
            raise ValueError('through via must join two explicit line layers')
        switches.append(tuple(hits))
    if _chain(edges + switches) != ends:
        raise ValueError('original endpoints or layers not restored')
    internal = {node for edge in original for node in edge} - ends
    # Moving a pad must not conceal a landing on the original chain.
    junctions = rows if original_board is data else chain(original_board['objects'], rows)
    for o in junctions:
        if o.get('net') != net or o.get('id') in ids:
            continue
        if o['kind'] == 'trace' and any((o['layer'], tuple(o[k])) in internal for k in ('start','end')):
            raise ValueError('existing branch at internal junction')
        if o['kind'] in ('via', 'pad') and any(
                (o.get('x'), o.get('y')) == xy and o.get('layer') in (None, 12, layer)
                for layer, xy in internal):
            raise ValueError('existing landing at internal junction')
    before = sum(LineString([a[1], b[1]]).length for a, b in original)
    after = sum(_track(p.points).length for p in lines)
    contacts = iter_changes if compact else changes
    return dict(net=net, excludedTraceIds=sorted(ids), endpointChainMatched=True,
                proposedTransitions=len(switches), oldLengthMil=before, newLengthMil=after,
                planarDeltaMil=after-before, contactChanges=contacts(original_board, data, old=old, candidates=candidates), limits='Nominal contacts only. Drills, '
                'plane contacts, other same-net branches, via depth and electrical continuity unverified.')


def overlay(projected, routes):
    excluded = set(routes.replace_trace_ids)
    rows = [o for o in projected['objects'] if o['id'] not in excluded]
    seen = {o['id'] for o in projected['objects']}
    require(not seen.intersection(f'lines[{i}]' for i in range(len(routes.lines))), 'candidate line ID collision')
    def append(key, xs, ys, radius, **obj):
        require(key not in seen, 'candidate ID collides with saved object')
        rows.append(dict(id=key, bbox=[min(xs)-radius, min(ys)-radius, max(xs)+radius, max(ys)+radius], **obj))
    for i, line in enumerate(routes.lines):
        for j, (a, z) in enumerate(zip(line.points, line.points[1:])):
            append(f'lines[{i}]:{j}', (a[0],z[0]), (a[1],z[1]), line.width/2,
                   kind='trace', net=line.net, layer=line.layer, start=a, end=z, width=line.width)
    for i, via in enumerate(routes.through):
        x, y = via.at
        append(f'through[{i}]', [x], [y], via.diameter/2, kind='via', net=via.net, layer=12,
               viaType='NORMAL', x=x, y=y, diameter=via.diameter, holeDiameter=via.hole_diameter)
    return dict(projected, objects=rows)


def route_preview(data, proposal, *, original=None, npth_track_mil=None):
    plan = Routes.model_validate(proposal)
    result = measure_routes(data, plan, original=original)[0]
    result['npthTrackScreen'] = track_screen(overlay(data, plan), npth_track_mil)
    return result


def measure_routes(data, proposal, *, original=None):
    plan = Routes.model_validate(proposal)
    if plan.pcb_sha256 != data['pcbSha256']:
        raise ValueError('PCB fingerprint changed')
    return measure_geometry(data, plan, plan.screen_mil, original=original)


def measure_geometry(data, plan, screen, *, original=None, compact=False):
    layers = frozenset(data['copperLayers'])
    if not layers or not (plan.lines or plan.through):
        raise ValueError('missing copper layers or candidates')
    candidates = []
    for i, p in enumerate(plan.lines):
        if p.layer not in layers:
            raise ValueError('unknown copper layer')
        candidates.append((f'lines[{i}]', p.net, {p.layer}, _track(p.points), p.width / 2))
    for i, v in enumerate(plan.through):
        if v.hole_diameter is not None and v.hole_diameter >= v.diameter:
            raise ValueError('invalid through drill')
        candidates.append((f'through[{i}]', v.net, layers, Point(v.at), v.diameter / 2))
    if any(net not in data['nets'] or not net.strip() for _, net, *_ in candidates):
        raise ValueError('unknown net')
    rows = data['objects']
    segments = sum(len(p.points)-1 for p in plan.lines) + len(plan.through)
    if segments * len(rows) > 2_000_000 or segments > 2048:
        raise ValueError('comparison budget exceeded')
    extra = {}
    if plan.replace_trace_ids:
        extra['replacement'] = _replacement(data, plan, original or data, candidates, compact=compact)
        exclude = set(plan.replace_trace_ids)
        rows = [o for o in rows if o.get('id') not in exclude]
    if plan.through:
        extra['viaSizeScreen'] = size_screen(data, plan.through)
    return dict(**extra, **_clearances(rows, layers, candidates, screen, compact=compact)), candidates


def pair_gaps(candidates, screen_mil, *, compact=False):
    for a, b in combinations(candidates, 2):
        if a[1] == b[1]:
            continue
        if a[2].isdisjoint(b[2]):
            if not compact:
                yield dict(first=a[0], second=b[0], differentLayers=True, gapMil=None, belowScreen=None)
        else:
            yield _gap(a, b, screen_mil)


def _clearances(rows, layers, candidates, screen_mil, *, compact=False):
    obstacles, skipped = [], {}
    parts = {o['id']: o for o in rows if o['kind']=='component'}
    for o in rows:
        pad_box = False
        kind, layer = o['kind'], o.get('layer')
        if kind == 'trace' and layer in layers and o.get('width') and o['width'] > 0:
            shape, radius, active = _track([o['start'], o['end']]), o['width']/2, {layer}
        elif kind == 'via' and o.get('viaType') == 'NORMAL' and o.get('diameter') and o['diameter'] > 0:
            shape, radius, active = Point(o['x'], o['y']), o['diameter']/2, layers
        elif (kind == 'copper' and o.get('primitiveType') == 'FILL' and o.get('fillStyle') == 'SOLID'
              and o.get('bbox') and layer in layers and o.get('width', 0) > 0):
            shape, radius, active = box(*o['bbox']), o['width']/2, {layer}
        elif kind == 'pad' and o.get('bbox') and (layer in layers or layer == 12):
            active, shape, radius, exact = geometry(o, parts, layers)
            pad_box = not exact
        else:
            if kind in ('trace','via','pad','arc','hole','constraint','copper','pour','poured','fill'):
                skipped[kind] = skipped.get(kind, 0) + 1
            continue
        obstacles.append((o['id'], o.get('net'), active, shape, radius, kind, pad_box))
    # Comparisons consume pair details lazily; the small routes API retains its full table.
    pairs = [] if compact else list(pair_gaps(candidates, screen_mil))
    items = []
    shapes = np.asarray([o[3] for o in obstacles], dtype=object)
    for a in candidates:
        key, net, active, g, radius = a
        distances = shapely.distance(g, shapes)
        others = ((float(distances[k])-radius-o[4], o[0], k) for k, o in enumerate(obstacles)
                  if net != o[1] and not active.isdisjoint(o[2]))
        near = min(others, default=None)
        closest = None
        if near is not None:
            obj = obstacles[near[2]]
            closest = dict(_gap(a, obj[:5], screen_mil), kind=obj[5], net=obj[1],
                           padBoxLowerBound=obj[6])
            if obj[5]=='copper':
                closest['fillBoxLowerBound']=True
        items.append(dict(id=key, net=net, layers=sorted(active), lengthMil=g.length,
                          simple=g.is_simple, nearestSaved=closest))
    return dict(units='mil', screenMil=screen_mil, candidates=items, between=pairs,
                skipped=skipped, connectivity='unknown', ruleCompliance='unknown',
                limits='Foreign nets only. Nominal pad cores, round ends and through vias; conservative boxes for '
                       'unsupported pads and solid fills. Negative means possible overlap. Caller screen is not a design rule. '
                       'No outline, region, hole, arc, poured copper, electrical or DRC verdict.')
