"""Conservative, bounded, same-layer routing on an already saved two-layer board."""
import heapq
import json
import math

import numpy as np
from shapely import contains_xy, prepare
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from .design import require
from .mcp_repairs import _finite_number, validate_repairs

MIL = .0254
SCALE = 20
DIRECTIONS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


def rules(board, layer):
    """Saved JLCEDA RULE line widths and grid spacing entries use mil, even with mm display units."""
    gaps, widths = [], []
    for (kind, key), row in board.pcb.items():
        if kind != 'RULE' or row.get('ruleState') != 'DEFAULT':
            continue
        rule = json.loads(key)[1]
        context = row['ruleContext']
        if rule == 'SAFE':
            for item in context['safeSpacing']:
                if item['isOpen'] and (context.get('isForAll') == 'ALL' or item['layerId'] == layer):
                    values = [n for cells in item['content'] for n in cells]
                    require(values and all(_finite_number(n) and n >= 0 for n in values), '铜间距规则无效')
                    # No mapping for unnamed native matrix columns: use the most conservative entry.
                    gaps.append(max(values) * MIL)
        elif rule == 'TRACK' and context['track']['isOpen']:
            entries = context['track']['content']
            for item in entries:
                if item['layerId'] == layer or len(entries) == 1:
                    low, high = item['stroMin'], item['stroMax']
                    require(_finite_number(low) and _finite_number(high) and 0 < low <= high, '线宽规则无效')
                    widths.append((low * MIL, high * MIL))
    require(gaps and min(gaps) > 0 and widths, '缺少当前层可用的间距或线宽规则')
    return max(gaps), max(w[0] for w in widths), min(w[1] for w in widths)


def _candidate_paths(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if min(abs(dx), abs(dy), abs(abs(dx)-abs(dy))) < 1e-5:
        yield [a, b]
        return
    distance = min(abs(dx), abs(dy))
    u, v = math.copysign(distance, dx), math.copysign(distance, dy)
    yield [a, (a[0]+u, a[1]+v), b]
    yield [a, (b[0]-u, b[1]-v), b]


def _grid_path(area, a, b):
    """A* with eight directions. Work is bounded and no endpoint bypasses obstacles."""
    low_x, low_y, high_x, high_y = area.bounds
    x0 = math.ceil(max(low_x, min(a[0], b[0])-6) * SCALE)
    y0 = math.ceil(max(low_y, min(a[1], b[1])-6) * SCALE)
    x1 = math.floor(min(high_x, max(a[0], b[0])+6) * SCALE)
    y1 = math.floor(min(high_y, max(a[1], b[1])+6) * SCALE)
    if (x1-x0+1) * (y1-y0+1) > 750000:
        return None
    grid = contains_xy(area, np.arange(x0, x1+1)[None, :] / SCALE,
                       np.arange(y0, y1+1)[:, None] / SCALE)

    def free(x, y):
        return x0 <= x <= x1 and y0 <= y <= y1 and grid[y-y0, x-x0]

    start, goal = [tuple(round(v*SCALE) for v in point) for point in (a, b)]
    if not free(*start) or not free(*goal) or start == goal:
        return None

    def remaining(x, y):
        dx, dy = abs(x-goal[0]), abs(y-goal[1])
        return 14*min(dx, dy) + 10*abs(dx-dy)

    origin = (*start, -1)
    distances, previous = {origin: 0}, {}
    queue = [(remaining(*start), 0, origin)]
    while queue and len(distances) <= 150000:
        _, cost, state = heapq.heappop(queue)
        if distances[state] != cost:
            continue
        x, y, last = state
        if (x, y) == goal:
            bends = []
            while state != origin:
                parent = previous[state]
                if parent != origin and parent[2] != state[2]:
                    bends.append((parent[0]/SCALE, parent[1]/SCALE))
                state = parent
            return [a, *reversed(bends), b]
        for direction, (dx, dy) in enumerate(DIRECTIONS):
            u, v = x+dx, y+dy
            if not free(u, v) or dx and dy and (not free(u, y) or not free(x, v)):
                continue
            nxt = (u, v, direction)
            score = cost + (14 if dx and dy else 10) + (12 if last not in (-1, direction) else 0)
            if score < distances.get(nxt, math.inf):
                distances[nxt], previous[nxt] = score, state
                heapq.heappush(queue, (score+remaining(u, v), score, nxt))
    return None


def plan_route(board, net, start, end, width_mm):
    """Return a suggestion only. No CLI and no implicit via, rip-up, or clearance relaxation."""
    require(isinstance(net, str) and net.strip(), '必须指定准确网络名')
    if (not all(isinstance(p, (tuple, list)) and len(p) == 2 and
                all(_finite_number(v) and abs(v) <= 1000 for v in p) for p in (start, end))
            or not _finite_number(width_mm) or not .05 <= width_mm <= 2
            or math.dist(start, end) < .05):
        return dict(status='unroutable', diagnostics=[dict(reason='invalid_parameters')],
                    fabricationApproved=False, message='端点或线宽无效，未修改工程。')
    a, b = tuple(start), tuple(end)
    objects = list(board.obstacles(None))
    candidates, diagnostics = [], []
    for layer in (1, 2):
        on_side = [(n, g) for _, _, n, side, g in objects if side in (12, layer)]
        if not all(any(n == net and g.distance(Point(p)) < .00001 for n, g in on_side) for p in (a, b)):
            diagnostics.append(dict(layer=layer, reason='endpoint_not_on_net'))
            continue
        try:
            gap, low, high = rules(board, layer)
        except (ValueError, TypeError, KeyError, IndexError):
            diagnostics.append(dict(layer=layer, reason='unknown_rules'))
            continue
        if not low-1e-6 <= width_mm <= high+1e-6:
            diagnostics.append(dict(layer=layer, reason='width_outside_rules'))
            continue
        # Offset polygons conservatively enough to include the chord error of circular buffers.
        inset = gap + width_mm/2 + .001
        exclusions = [g.buffer(inset, quad_segs=32) for n, g in on_side if n != net]
        area = board.edge.buffer(-inset).difference(unary_union(exclusions))
        unblocked = [piece for piece in getattr(area, 'geoms', [area])
                     if piece.contains(Point(a)) and piece.contains(Point(b))]
        if not unblocked:
            diagnostics.append(dict(layer=layer, clearanceMm=gap, reason='blocked_or_disconnected'))
            continue
        area = unblocked[0]
        prepare(area)

        def consider(path):
            if not path or len(path) > 25:
                return False
            line = LineString(path)
            if not line.is_simple or not area.contains_properly(line):
                return False
            payload = dict(lines=[[net, layer, *u, *v, width_mm] for u, v in zip(path, path[1:])])
            try:
                validate_repairs(payload, {net}, board.edge)
            except ValueError:
                return False
            bends = len(path)-2
            score = line.length + .35*bends
            candidates.append((score, dict(status='planned', repairs=payload, layer=layer,
                                           lengthMm=round(line.length, 6), bends=bends,
                                           clearanceMm=round(gap, 6), requiresNativeCheck=True,
                                           fabricationApproved=False)))
            return True

        if not any(consider(path) for path in _candidate_paths(a, b)):
            if not consider(_grid_path(area, a, b)):
                diagnostics.append(dict(layer=layer, clearanceMm=gap, reason='no_safe_grid_path'))
    if not candidates:
        return dict(status='unroutable', diagnostics=diagnostics, fabricationApproved=False,
                    message='当前保守间距和局部网格内未找到安全的同层路径，未修改工程。')
    return min(candidates, key=lambda candidate: candidate[0])[1]
