"""Trace a reproducible centreline chain between saved pad centres, in mil."""
from collections import defaultdict
from heapq import heappop, heappush
from math import dist, floor, isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Saved pad and via centres have fewer decimal places than LINE endpoints.
# Exact LINE junctions take priority. See _roundtrip_graph for the CLI save case.
CENTER_TOLERANCE = 0.0001
MAX_STEPS = 128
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


class PathEvidence(BaseModel):
    start: Endpoint
    end: Endpoint
    status: Literal['unknown', 'different_nets', 'chain_found'] = 'unknown'
    reason: str
    net: str | None = None
    centerDistanceMil: float | None = None
    planarLengthMil: float | None = None
    minTraceWidthMil: float | None = None
    narrowestTraceIds: list[str] = Field(default_factory=list)
    layerChanges: int | None = None
    steps: list[Step] = Field(default_factory=list)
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
    planarLengthMil: float | None
    layerChanges: int | None
    minTraceWidthMil: float | None
    narrowestTraceIds: list[str]


class PathSummary(BaseModel):
    method: str
    electricalConnectivityVerified: Literal[False]
    centerToleranceMil: float
    paths: list[PathBrief]


def summarize_paths(rows):
    """Share method and limits once. Keep measurements, not per-step geometry."""
    paths = [dict(start=r['start']['selector'], end=r['end']['selector'],
                  orderedIds=[step['id'] for step in r['steps']],
                  **{k: r[k] for k in ('net', 'status', 'reason', 'planarLengthMil', 'layerChanges',
                                       'minTraceWidthMil', 'narrowestTraceIds')}) for r in rows]
    method = ROUNDTRIP_METHOD if any(p['reason'] == ROUNDTRIP_REASON for p in paths) else rows[0]['method']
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


def _contact(index, layer, center):
    # Multiple near matches would require guessing which end is the contact.
    x, y = _cell(center)
    near = [node for i in (x-1, x, x+1) for j in (y-1, y, y+1)
            for node in index.get((layer, i, j), ()) if dist(center, node[1:]) <= CENTER_TOLERANCE]
    return near[0] if len(near) == 1 else None


def _graph(objects, layers):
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
    if layers == {1, 2}:
        bridges = defaultdict(list)
        for via in vias:
            if via['layer'] != 12 or via.get('viaType') != 'NORMAL':
                continue
            hole, diameter = via.get('holeDiameter'), via.get('diameter')
            if not all(type(v) in (int, float) and isfinite(v) for v in (hole, diameter)):
                continue
            if not 0 < hole < diameter:
                continue
            a, b = [_contact(index, layer, (via['x'], via['y'])) for layer in (1, 2)]
            if a and b:
                bridges[a, b].append(via)
        for (a, b), matches in bridges.items():
            if len(matches) == 1:
                via, = matches
                graph[a].append((b, via, 0.0))
                graph[b].append((a, via, 0.0))
    return graph, index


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


def path_evidence(snapshot, pairs):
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
        graph, index = graphs[net]
        start, end = [_contact(index, pad.layer, pad.centerMil) for pad in (left, right)]
        if not start or not end or start == end:
            result.reason = 'no_unique_endpoint'
            return result
        steps = _shortest(graph, start, end)
        estimated = False
        if not steps:
            if net not in estimates:
                estimates[net] = _roundtrip_graph(graph, index)
            if estimates[net]:
                steps = _shortest(estimates[net], start, end)
                estimated = bool(steps)
        widths = [step.widthMil for step in steps if step.kind == 'trace']
        if not widths:
            result.reason = 'no_supported_chain'
            return result
        if len(steps) > MAX_STEPS:
            result.reason = 'step_limit'
            return result
        result.status = 'chain_found'
        result.reason = ROUNDTRIP_REASON if estimated else 'saved_centerlines'
        if estimated:
            result.method = ROUNDTRIP_METHOD
        result.steps = steps
        result.layerChanges = len(steps) - len(widths)
        result.planarLengthMil = sum(step.planarLengthMil for step in steps)
        result.minTraceWidthMil = min(widths)
        result.narrowestTraceIds = [s.id for s in steps if s.widthMil == result.minTraceWidthMil]
        return result

    return [evaluate(pair).model_dump() for pair in pairs]
