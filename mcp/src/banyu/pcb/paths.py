"""Trace a reproducible centreline chain between saved pad centres, in mil."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from heapq import heappop, heappush, nsmallest
from math import dist, floor, isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Saved pad and via centres have fewer decimal places than LINE endpoints.
# Exact LINE junctions take priority. See _roundtrip_graph for the CLI save case.
CENTER_TOLERANCE = 0.0001
MAX_STEPS = 128
MAX_ENDPOINT_PAIRS = 250_000
ROUNDTRIP_REASON = 'rounded_line_candidate'
ROUNDTRIP_METHOD = ('Exact chains first. rounded_line_candidate estimates a chain across a LINE with both '
                    'ends and width saved to 4 decimals (mil). Both ends must uniquely match higher precision '
                    'junctions after rounding. Lengths use saved segments only. Verify with native DRC. '
                    'No pours, interiors, barrels or electrical connectivity inference.')


class PathPair(BaseModel):
    model_config = ConfigDict(extra='forbid')
    start: str = Field(min_length=1, max_length=256)
    end: str = Field(min_length=1, max_length=256)


class Endpoint(BaseModel):
    selector: str
    candidateCount: int
    candidateIds: list[str]
    ref: str | None = None
    pin: str | None = None
    net: str | None = None
    layer: int | None = None
    centerMil: tuple[float, float] | None = None


class Step(BaseModel):
    kind: Literal['trace', 'via']
    id: str
    fromLayer: int
    toLayer: int
    startMil: tuple[float, float]
    endMil: tuple[float, float]
    widthMil: float | None
    planarLengthMil: float


class TraceJunction(BaseModel):
    layer: int
    pointMil: tuple[float, float]
    traceCount: int
    traceIds: list[str]
    maxWidthMil: float


class UnmatchedCenter(BaseModel):
    layer: int
    pointMil: tuple[float, float]
    kind: Literal['pad', 'via']
    id: str


class EndpointComparison(BaseModel):
    status: Literal['unique', 'ambiguous', 'no_common_layer', 'pair_limit']
    startNodeCount: int
    endNodeCount: int
    sameLayerPairs: int
    separationMil: float | None = None
    startSide: TraceJunction | UnmatchedCenter | None = None
    endSide: TraceJunction | UnmatchedCenter | None = None
    method: str = ('Nearest same-layer LINE endpoints in the two exact components. '
                   'Inspect only. Centre separation is not copper clearance, an open circuit '
                   'or a routing instruction. Check native DRC.')


class PathEvidence(BaseModel):
    start: Endpoint
    end: Endpoint
    status: Literal['unknown', 'different_nets', 'chain_found'] = 'unknown'
    reason: str
    net: str | None = None
    centerDistanceMil: float | None = None
    planarToDirectRatio: float | None = None
    planarLengthMil: float | None = None
    minTraceWidthMil: float | None = None
    narrowestTraceIds: list[str] = Field(default_factory=list)
    layerChanges: int | None = None
    steps: list[Step] = Field(default_factory=list)
    endpointComparison: EndpointComparison | None = None
    electricalConnectivityVerified: Literal[False] = False
    centerToleranceMil: float = CENTER_TOLERANCE
    method: str = ('Shortest planar chain of exact same-net LINE ends. Pad/via centres only. '
                   'NORMAL vias on two copper layers only. No pours, interiors, barrels or current inference. '
                   'Missing chain does not prove an open circuit.')


class PathBrief(BaseModel):
    start: str
    end: str
    net: str | None
    status: Literal['unknown', 'different_nets', 'chain_found']
    reason: str
    orderedIds: list[str]
    centerDistanceMil: float | None
    planarToDirectRatio: float | None
    planarLengthMil: float | None
    layerChanges: int | None
    minTraceWidthMil: float | None
    narrowestTraceIds: list[str]


class PathSummary(BaseModel):
    method: str
    electricalConnectivityVerified: Literal[False]
    centerToleranceMil: float
    paths: list[PathBrief]


def requested_pair_paths(pair, rows):
    """Compare only one explicitly requested chain on each saved polarity."""
    if not pair['unambiguousPolarity']:
        return None
    nets = (pair['positive'][0], pair['negative'][0])
    sides = [[row for row in rows if row['net'] == net] for net in nets]
    if not all(sides):
        return None
    result = dict(status='unknown', effectiveLimits='unknown', electricalConnectivityVerified=False)
    if any(len(side) != 1 for side in sides):
        return dict(result, reason='multiple_requested_paths')
    positive, negative = (side[0] for side in sides)
    if any(row['status'] != 'chain_found' or row['planarLengthMil'] is None
           for row in (positive, negative)):
        return dict(result, reason='missing_chain')
    for role, row in (('positive', positive), ('negative', negative)):
        result[role] = dict(start=row['start']['selector'], end=row['end']['selector'],
                            net=row['net'], planarLengthMil=row['planarLengthMil'],
                            layerChanges=row['layerChanges'], reason=row['reason'])
    return dict(result, status='planar_estimate',
                spreadMil=abs(positive['planarLengthMil'] - negative['planarLengthMil']))


def summarize_paths(rows):
    """Share method and limits once. Keep measurements, not per-step geometry."""
    paths = [dict(start=r['start']['selector'], end=r['end']['selector'],
                  orderedIds=[step['id'] for step in r['steps']],
                  **{k: r[k] for k in ('net', 'status', 'reason', 'planarLengthMil', 'layerChanges',
                                       'minTraceWidthMil', 'narrowestTraceIds', 'centerDistanceMil',
                                       'planarToDirectRatio')}) for r in rows]
    method = ROUNDTRIP_METHOD if any(p['reason'] == ROUNDTRIP_REASON for p in paths) else next(
        (r['method'] for r in rows if r['reason'] == 'saved_centerlines'), rows[0]['method'])
    if any(p['reason']==PAD_CONTACT for p in paths) and PAD_METHOD not in method:
        method += " " + PAD_METHOD
    if any(p['reason'] in (OFFSET_REASON, 'ambiguous_offset_contact') for p in paths) and OFFSET_METHOD not in method:
        method += " " + OFFSET_METHOD
    return PathSummary(paths=paths, method=method, electricalConnectivityVerified=False,
                       centerToleranceMil=rows[0]['centerToleranceMil']).model_dump()


def _resolve(pads, selector):
    matches = [p for p in pads if selector in (p['id'], f"{p['ref']}.{p['pin']}")]
    endpoint = Endpoint(selector=selector, candidateCount=len(matches),
                        candidateIds=sorted(p['id'] for p in matches)[:16])
    if len(matches) == 1:
        pad = matches[0]
        endpoint.ref, endpoint.pin = pad['ref'], pad['pin']
        endpoint.layer, endpoint.net = pad['layer'], pad['net']
        endpoint.centerMil = (pad['x'], pad['y'])
    return endpoint


def _cell(center):
    return tuple(floor(v / CENTER_TOLERANCE) for v in center)


def _near(index, layer, center):
    x, y = _cell(center)
    return [node for i in (x-1, x, x+1) for j in (y-1, y, y+1)
            for node in index.get((layer, i, j), ()) if dist(center, node[1:]) <= CENTER_TOLERANCE]


def _graph(objects, layers, *, candidate=False):
    graph = defaultdict(list)
    vias = []
    for row in sorted(objects, key=lambda o: o['id']):
        if row['kind'] == 'via':
            vias.append(row)
        if row['kind'] != 'trace' or row['layer'] not in layers:
            continue
        width = row.get('width')
        if type(width) not in (int, float) or not isfinite(width) or width <= 0:
            continue
        a, b = [(row['layer'], *row[key]) for key in ('start', 'end')]
        length = dist(a[1:], b[1:])
        if length > 0 and isfinite(length):
            graph[a].append((b, row, length))
            graph[b].append((a, row, length))
    index = defaultdict(list)
    for node in graph:
        index[node[0], *_cell(node[1:])].append(node)
    unpaired = defaultdict(list)
    if layers == {1, 2} or candidate:
        bridges = defaultdict(list)
        for via in vias:
            if via['layer'] != 12 or via.get('viaType') != 'NORMAL':
                continue
            hole, diameter = via.get('holeDiameter'), via.get('diameter')
            if not all(type(v) in (int, float) and isfinite(v) for v in (hole, diameter)):
                continue
            if not 0 < hole < diameter:
                continue
            center = via['x'], via['y']
            if candidate and len(layers) > 2:
                # No inferred plane contacts. Only two explicit, unique LINE
                # nodes may be bridged. A third contacted layer needs review.
                hits = [node for layer in sorted(layers) for node in _near(index, layer, center)]
                if len(hits) != 2 or hits[0][0] == hits[1][0]:
                    continue
                if any(n[0] not in (1, 2) for n in hits) and via.get('unusedInnerLayers') != []:
                    continue
                bridges[tuple(hits)].append(via)
                continue
            a, b = [_near(index, layer, center) for layer in (1, 2)]
            if len(a) == len(b) == 1:
                bridges[a[0], b[0]].append(via)
            elif len(a) + len(b) == 1:
                # The opposite face is a review location only, never an edge.
                unpaired[(a or b)[0]].append((2 if a else 1, center, via['id']))
        for (a, b), matches in bridges.items():
            if len(matches) == 1:
                via, = matches
                graph[a].append((b, via, 0.0))
                graph[b].append((a, via, 0.0))
    return graph, index, unpaired


def _roundtrip_graph(graph, index):
    """Add a candidate only for an isolated segment corroborated at both ends.

    A CLI save can round a new LINE to four decimal places and retain the
    surrounding original coordinates. Never merge nearby nodes globally.
    """
    def match(node, width):
        layer, x, y = node
        if len(graph[node]) != 1 or (round(x, 4), round(y, 4)) != (x, y):
            return None
        i, j = _cell((x, y))
        near = [n for u in (i-1, i, i+1) for v in (j-1, j, j+1)
                for n in index.get((layer, u, v), ())
                if n != node and dist(node[1:], n[1:]) <= CENTER_TOLERANCE]
        if len(near) != 1:
            return None
        other, = near
        if (round(other[1], 4), round(other[2], 4)) != (x, y):
            return None
        if any(r['kind'] == 'trace' and round(r['width'], 4) == width for _, r, _ in graph[other]):
            return other
        return None

    candidates = {}
    for a, edges in graph.items():
        if len(edges) != 1:
            continue
        b, row, length = edges[0]
        if a >= b or row['kind'] != 'trace' or length <= 2 * CENTER_TOLERANCE:
            continue
        width = row['width']
        if width != round(width, 4) or width <= 2 * CENTER_TOLERANCE:
            continue
        left, right = match(a, width), match(b, width)
        if left and right and left != right:
            candidates.setdefault(left, list(graph[left])).append((right, dict(row, savedEnds=(a, b)), length))
            candidates.setdefault(right, list(graph[right])).append((left, dict(row, savedEnds=(b, a)), length))
    return {**graph, **candidates} if candidates else None


def _shortest(graph, start, end):
    # Prefer fewer layer changes for equal planar lengths. Sorted insertion and
    # coordinate ordering keep ties reproducible across record permutations.
    best = {start: (0.0, 0)}
    previous = {}
    queue = [(0.0, 0, start)]
    while queue:
        length, changes, node = heappop(queue)
        if (length, changes) != best[node]:
            continue
        if node == end:
            break
        for target, row, cost in graph[node]:
            score = length + cost, changes + (row['kind'] == 'via')
            if target not in best or score < best[target]:
                best[target] = score
                previous[target] = node, row, cost
                heappush(queue, (*score, target))
    if end not in previous:
        return []
    steps = []
    node = end
    while node != start:
        source, row, cost = previous[node]
        a, b = row.get('savedEnds', (source, node))
        steps.append(Step(kind=row['kind'], id=row['id'], fromLayer=source[0], toLayer=node[0],
                          startMil=a[1:], endMil=b[1:], widthMil=row.get('width'),
                          planarLengthMil=cost))
        node = source
    return steps[::-1]


def _component(graph, root):
    """Group the exact nodes reachable from one pad by their copper layer."""
    by_layer = defaultdict(set)
    todo = [root]
    while todo:
        node = todo.pop()
        if node not in by_layer[node[0]]:
            by_layer[node[0]].add(node)
            todo.extend(target for target, _, _ in graph[node])
    return by_layer


def _compare_endpoints(graph, unpaired, start, end, pads):
    def locations(node, pad):
        centers = {}
        if node is None:
            key = (pad.layer, *pad.centerMil)
            centers[key] = UnmatchedCenter(kind='pad', id=pad.candidateIds[0],
                                          layer=pad.layer, pointMil=pad.centerMil)
            return {pad.layer: {key}}, centers
        side = _component(graph, node)
        for source, vias in unpaired.items():
            if len(vias) == 1 and source in side.get(source[0], ()):
                layer, center, ident = vias[0]
                key = (layer, *center)
                centers[key] = UnmatchedCenter(kind='via', id=ident, layer=layer, pointMil=center)
                side[layer].add(key)
        return side, centers

    left, starts = locations(start, pads[0])
    right, ends = locations(end, pads[1])
    common = left.keys() & right.keys()
    count = sum(len(left[k]) * len(right[k]) for k in common)
    sizes = dict(startNodeCount=sum(map(len, left.values())),
                 endNodeCount=sum(map(len, right.values())), sameLayerPairs=count)
    if starts or ends:
        sizes['method'] = ('Nearest same-layer LINE endpoints or unmatched pad/via centres. '
                           'Centres are review locations only, never extra path edges. '
                           'Separation is not clearance, an open circuit or a routing instruction. Check native DRC.')
    if not count or count > MAX_ENDPOINT_PAIRS:
        return EndpointComparison(status='pair_limit' if count else 'no_common_layer', **sizes)

    # Never select a winner from a partial search or from a near tie.
    nearest = nsmallest(2, ((dist(a, b), a, b) for k in common for a in left[k] for b in right[k]))
    separation, a, b = nearest[0]
    if len(nearest) > 1 and nearest[1][0] - separation <= CENTER_TOLERANCE:
        return EndpointComparison(status='ambiguous', separationMil=separation, **sizes)

    def junction(node, centers):
        if node in centers:
            return centers[node]
        traces = [r for _, r, _ in graph[node] if r['kind'] == 'trace']
        return TraceJunction(layer=node[0], pointMil=node[1:], traceCount=len(traces),
                             traceIds=sorted(t['id'] for t in traces)[:16],
                             maxWidthMil=max(t['width'] for t in traces))

    return EndpointComparison(status='unique', separationMil=separation,
                              startSide=junction(a, starts), endSide=junction(b, ends), **sizes)


PAD_CONTACT = "pad_interior_candidate"
PAD_METHOD = ("pad_interior_candidate: an isolated saved segment terminates in the inscribed "
              "circle of a solid SMD pad and has a unique rounded endpoint at the other "
              "component. No centreline length or connectivity inferred. Check native DRC.")


def pad_contact(graph, index, pad, opposite):
    """Return one geometric clue, without adding an edge to the centreline graph."""
    shape = pad.get("shape") or {}
    if pad.get("layer") not in (1, 2) or shape.get("padType") not in ("RECT", "ELLIPSE", "OVAL"):
        return None
    sizes = (shape.get("width"), shape.get("height"))
    if not all(type(x) in (int,float) and isfinite(x) and x > 0 for x in sizes):
        return None
    radius = min(sizes)/2
    candidates = []
    for node,edges in graph.items():
        if node[0] != pad["layer"] or len(edges) != 1:
            continue
        far,line,length = edges[0]
        if line["kind"] != "trace" or len(graph[far]) != 1 or length <= 2*CENTER_TOLERANCE:
            continue
        offset = dist(node[1:], (pad["x"],pad["y"]))
        margin = radius - offset - line["width"]/2
        if offset <= CENTER_TOLERANCE or margin <= CENTER_TOLERANCE:
            continue
        if any(round(v,4)!=v for v in (*node[1:],*far[1:],line["width"])):
            continue
        neighbours = [n for n in _near(index,far[0],far[1:]) if n != far]
        if len(neighbours)!=1:
            continue
        other, = neighbours
        if tuple(round(x,4) for x in other[1:]) != far[1:]:
            continue
        if not any(r["kind"]=="trace" and round(r["width"],4)==line["width"] for _,r,_ in graph[other]):
            continue
        candidates.append((other,dict(id=line["id"],pad=pad["id"],marginMil=margin,
                                      offsetMil=offset,junctionErrorMil=dist(other[1:],far[1:]))))
        if len(candidates)>1:
            return None
    if candidates:
        other, clue = candidates[0]
        if other in _component(graph,opposite).get(other[0],()):
            return clue
    return None


OFFSET_REASON = 'offset_pad_candidate'
OFFSET_METHOD = ('offset_pad_candidate: unique line contacts in inscribed SMD circles, counting a terminal and its adjacent unbranched bend as one. '
                 'Planar distance between those ends, excluding offsets to pad centres and barrel length. '
                 'NORMAL via candidates between two unique contacts only. Inner contacts require an explicit '
                 'empty unused-layer list. Axis-aligned lines split at exact endpoints. '
                 'Steps may cover part of a saved LINE. Not electrical connectivity or timing verification.')


def _candidate_graph(objects, layers):
    """Separate candidate graph. Never modify exact chains or join nearby LINE ends."""
    if not {1, 2} <= layers:
        return {}
    rows = []
    axes = defaultdict(set)
    for row in objects:
        if row['kind'] == 'via':
            # Multilayer NORMAL records may omit layerId.
            if row.get('layer') in (None, 12) and row.get('viaType') == 'NORMAL':
                rows.append(dict(row, layer=12))
        elif row['kind'] == 'trace' and row['layer'] in layers:
            for x, y in (row['start'], row['end']):
                axes[row['layer'], 0, y].add(x)
                axes[row['layer'], 1, x].add(y)
    axes = {key: sorted(values) for key, values in axes.items()}
    for row in objects:
        if row['kind'] != 'trace' or row['layer'] not in layers:
            continue
        a, b = row['start'], row['end']
        if a[0] != b[0] and a[1] != b[1]:
            rows.append(row)
            continue
        axis = int(a[0] == b[0])
        lo, hi = sorted((a[axis], b[axis]))
        ticks = axes[row['layer'], axis, a[1-axis]]
        first, last = bisect_left(ticks, lo), bisect_right(ticks, hi)
        if last-first > MAX_STEPS or len(rows)+last-first > MAX_ENDPOINT_PAIRS:
            return {}
        points = [list(a) for _ in range(last-first)]
        for point, value in zip(points, ticks[first:last]):
            point[axis] = value
        rows.extend(dict(row, start=x, end=y) for x, y in zip(points, points[1:]))
    return _graph(rows, layers, candidate=True)[0]


def _offset_nodes(graph, pad):
    shape = pad.get('shape') or {}
    if pad['layer'] not in (1, 2) or shape.get('padType') not in ('RECT', 'ELLIPSE', 'OVAL'):
        return []
    sizes = shape.get('width'), shape.get('height')
    if not all(type(v) in (float, int) and isfinite(v) and v > 0 for v in sizes):
        return []
    radius = min(sizes)/2
    found = []
    for node, edges in graph.items():
        if node[0] != pad['layer']:
            continue
        offset = dist(node[1:], (pad['x'], pad['y']))
        if offset > radius:
            continue
        if any(r['kind'] != 'trace' or offset + r['width']/2 + CENTER_TOLERANCE >= radius
               for _, r, _ in edges):
            continue
        found.append(node)
        if len(found) > 2:
            return found
    if len(found) == 2:
        # A single unbranched stub may have its last bend inside the same pad.
        # Keep the actual terminal, never rank separate contacts by proximity.
        a, b = sorted(found, key=lambda node: len(graph[node]))
        if len(graph[a]) == 1 and len(graph[b]) == 2 and graph[a][0][0] == b:
            return [a]
    return found


def path_evidence(snapshot, pairs, *, compare_endpoints=True):
    pads = []
    nets = defaultdict(list)
    for obj in snapshot['objects']:
        if obj['kind'] == 'pad':
            pads.append(obj)
        elif obj['kind'] in ('trace', 'via'):
            nets[obj['net']].append(obj)
    layers = set(snapshot['copperLayers'])
    graphs = {}
    estimates = {}
    candidates = {}
    by_id = {p["id"]: p for p in pads}

    def evaluate(pair):
        left, right = [_resolve(pads, selector) for selector in (pair.start, pair.end)]
        result = PathEvidence(start=left, end=right, reason='pad_not_found')
        if not left.candidateCount or not right.candidateCount:
            return result
        if left.candidateCount > 1 or right.candidateCount > 1:
            result.reason = 'ambiguous_pad'
            return result
        if left.candidateIds == right.candidateIds:
            result.reason = 'same_pad'
            return result
        if not all((pad.net or '').strip() for pad in (left, right)):
            result.reason = 'unnamed_net'
            return result
        if left.net != right.net:
            result.status = result.reason = 'different_nets'
            return result
        net = result.net = left.net
        result.centerDistanceMil = dist(left.centerMil, right.centerMil)
        if left.layer not in layers or right.layer not in layers:
            result.reason = 'unsupported_pad_layer'
            return result
        if net not in graphs:
            graphs[net] = _graph(nets[net], layers)
        graph, index, unpaired = graphs[net]
        contacts = [_near(index, pad.layer, pad.centerMil) for pad in (left, right)]
        start, end = [nodes[0] if len(nodes) == 1 else None for nodes in contacts]
        offset = False
        if (not start or not end) and all(len(nodes) <= 1 for nodes in contacts):
            if net not in candidates:
                candidates[net] = _candidate_graph(nets[net], layers)
            candidate = candidates[net]
            nodes = [_offset_nodes(candidate, by_id[p.candidateIds[0]]) for p in (left, right)]
            if any(len(matches) > 1 for matches in nodes):
                result.reason = 'ambiguous_offset_contact'
                result.method = OFFSET_METHOD
                return result
            a, b = [matches[0] if matches else None for matches in nodes]
            if a and b and a != b and (not start or start == a) and (not end or end == b):
                offset = True
                graph, start, end = candidate, a, b
        if not start or not end or start == end:
            result.reason = 'no_unique_endpoint'
            if compare_endpoints and sum(map(len, contacts)) == 1:
                result.endpointComparison = _compare_endpoints(graph, unpaired, start, end, (left, right))
            return result
        steps = _shortest(graph, start, end)
        estimated = False
        if offset and not steps:
            result.reason = 'no_supported_chain'
            return result
        if not steps:
            if net not in estimates:
                estimates[net] = _roundtrip_graph(graph, index)
            if estimates[net]:
                steps = _shortest(estimates[net], start, end)
                estimated = bool(steps)
        widths = [step.widthMil for step in steps if step.kind == 'trace']
        if not widths:
            result.reason = 'no_supported_chain'
            if not steps:
                clues = [pad_contact(graph,index,pad,opposite)
                         for endpoint,opposite in ((left,end),(right,start))
                         for pad in pads if pad["id"]==endpoint.candidateIds[0]]
                if sum(bool(c) for c in clues)==1:
                    result.reason = PAD_CONTACT
                    result.method = PAD_METHOD
            # A via-only route has no trace length, but the nodes are connected.
            if compare_endpoints and not steps:
                result.endpointComparison = _compare_endpoints(graph, unpaired, start, end, (left, right))
            return result
        if len(steps) > MAX_STEPS:
            result.reason = 'step_limit'
            return result
        result.status = 'chain_found'
        result.reason = ROUNDTRIP_REASON if estimated else 'saved_centerlines'
        if offset:
            result.reason = OFFSET_REASON
            result.method = OFFSET_METHOD
        elif estimated:
            result.method = ROUNDTRIP_METHOD
        result.steps = steps
        result.layerChanges = len(steps) - len(widths)
        result.planarLengthMil = sum(step.planarLengthMil for step in steps)
        # Offset contacts omit pad approach distances; their ratio is not comparable.
        if result.reason == 'saved_centerlines' and result.centerDistanceMil > CENTER_TOLERANCE:
            result.planarToDirectRatio = result.planarLengthMil / result.centerDistanceMil
        result.minTraceWidthMil = min(widths)
        result.narrowestTraceIds = [s.id for s in steps if s.widthMil == result.minTraceWidthMil]
        return result

    return [evaluate(pair).model_dump() for pair in pairs]
