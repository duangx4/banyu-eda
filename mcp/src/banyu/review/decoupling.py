"""Caller-selected supply and ground pairs, with independent planar and barrel evidence."""
from collections import defaultdict, deque
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
import shapely as sh
from shapely.geometry import Point

from ..core.values import MIL_MM, require
from ..easyeda.board import xy
from ..knowledge.exports import reason
from ..pcb.paths import _graph, _shortest, MAX_STEPS
from .cam import SIDES, one
from .surfaces import claim


class Leg(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    start: str = Field(min_length=1, max_length=256)
    end: str = Field(min_length=1, max_length=256)
    net: str = Field(min_length=1, max_length=128)


class DecouplingPair(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    supply: Leg
    ground: Leg


DecouplingPairs = Annotated[list[DecouplingPair], Field(min_length=1, max_length=16)]


def endpoints(pair, pads):
    result = []
    for leg in (pair.supply, pair.ground):
        require(leg.start in pads and leg.end in pads, '需使用唯一的位号.脚号')
        a, b = pads[leg.start], pads[leg.end]
        require(a.side in SIDES and b.side in SIDES and a.ref != b.ref, '仅核对两个不同器件的贴片脚')
        require(leg.net.strip() and a.net == b.net == leg.net, '端点与指定网络不符')
        result.append((a, b))
    (a, b), (c, d) = result
    require(a.net != c.net and a.ref == c.ref and b.ref == d.ref, '供地网须不同，且对应相同器件和电容')
    return result


class Topology:
    def __init__(self, faces, drills):
        regions = {s: list(sh.get_parts(faces[s].copper.difference(drills.cut))) for s in SIDES}
        trees = {s: sh.STRtree(values) for s, values in regions.items()}
        self.pads, owners = {}, {}
        self.edges = defaultdict(list)
        for side, face in faces.items():
            for key, p in face.pads.items():
                if p.side == 12:
                    continue
                i = one(trees[side].query(p.point, predicate='covered_by'), '扣孔后焊盘归属不唯一')
                self.pads[key] = (side, i)
                claim(owners, (side, i), p.net, key)
        for index, (key, net) in drills.barrels.items():
            hole = drills.holes[index]
            rim = hole.buffer(.010).difference(hole)
            nodes = []
            for side in SIDES:
                hits = [i for i in trees[side].query(rim) if regions[side][i].intersection(rim).area > 1e-8]
                node = side, one(hits, '孔外窄环与扣孔铜区相交不唯一')
                claim(owners, node, net, key)
                nodes.append(node)
            a, b = nodes
            self.edges[a].append((b, key))
            self.edges[b].append((a, key))
        self.stats = dict(status='geometry_only', identified=len(owners),
                          unseeded=sum(map(len, regions.values()))-len(owners), platedEdges=len(drills.barrels),
                          rimMm=.010, minIntersectionMm2=1e-8)
        self.owners = owners

    def route(self, a, b):
        start, end = self.pads[a.label], self.pads[b.label]
        queue, previous = deque([start]), {start: None}
        while queue:
            node = queue.popleft()
            if node == end:
                path = []
                while node != start:
                    node, key = previous[node]
                    path.append(key)
                return dict(status='nominal', minimumBarrels=len(path), sameCopperRegion=not path,
                            onePossibleChain=path[::-1][:MAX_STEPS], truncated=len(path)>MAX_STEPS)
            for target, key in self.edges[node]:
                if target not in previous:
                    previous[target] = (node, key)
                    queue.append(target)
        return dict(status='unknown', reason='未追到名义铜链，不等于断路')


def reference_groups(faces, drills, net):
    """A seeded copper island may contain only via rims, even on both faces."""
    require(net and net.strip() and faces.keys() == SIDES.keys(), '需参考网和双面铜图')
    topology = Topology(faces, drills)
    pads = defaultdict(set)
    for label, node in topology.pads.items():
        pads[node].add(label)
    via_keys = {'via:' + uid: uid for uid, (_, name) in drills.vias.items() if name == net}
    seen, groups = set(), []
    for start, owner in topology.owners.items():
        if owner != net or start in seen:
            continue
        stack, labels, vias = [start], set(), set()
        seen.add(start)
        while stack:
            node = stack.pop()
            labels.update(pads[node])
            for target, key in topology.edges[node]:
                if key in via_keys:
                    vias.add(via_keys[key])
                else:
                    labels.add(key)  # Plated component pad, not a free via.
                if target not in seen:
                    seen.add(target)
                    stack.append(target)
        groups.append(dict(padCount=len(labels), viaCount=len(vias), pads=sorted(labels)[:48],
                           viaIds=sorted(vias)[:48], truncated=len(labels)>48 or len(vias)>48))
    require(groups and sum(g['viaCount'] for g in groups)==len(via_keys), '未找到参考铜或未覆盖全部参考孔')
    groups.sort(key=lambda g: (g['padCount'], g['viaIds'], g['pads']))
    return dict(status='geometry_only', referenceNet=net, groups=groups[:16], groupCount=len(groups),
                viaOnlyCount=sum(not g['padCount'] for g in groups), postDrill=topology.stats,
                truncated=len(groups)>16 or any(g['truncated'] for g in groups),
                electricalConnectivityVerified=False,
                method='按扣孔后铜区和镀孔外窄环分组。仅过孔组未追到焊盘，名义投影仍含这些铜区。'
                       '有焊盘也不证明接回目标参考点。分组和缺口均不替代原生电气复验。')


def graphs_for(board, nets):
    objects = defaultdict(list)
    for (kind, uid), row in board.pcb.items():
        if kind not in ('VIA', 'LINE') or row['netName'] not in nets:
            continue
        if kind == 'VIA':
            item = dict(kind='via', id=uid, layer=12, viaType=row['viaType'], x=row['centerX'],
                        y=row['centerY'], holeDiameter=row['holeDiameter'], diameter=row['viaDiameter'])
        else:
            item = dict(kind='trace', id=uid, layer=row['layerId'], width=row['width'],
                        start=(row['startX'], row['startY']), end=(row['endX'], row['endY']))
        objects[row['netName']].append(item)
    return {net: _graph(objects[net], {1, 2})[0] for net in nets}


def trace_chain(graph, a, b, faces):
    def contacts(pad):
        shape = faces[pad.side].flashes[pad.label]
        return {k: point.distance(pad.point) for k in graph if k[0] == pad.side
                and shape.covers(point := Point(xy(*k[1:])))}
    starts, ends = contacts(a), contacts(b)
    require(len(starts)*len(ends) <= 64 and not starts.keys() & ends.keys(), '接入点过多或共用端点')
    # Prioritize centre contacts; never join disconnected LINE ends by rounding.
    for kind in ('center_2um', 'in_pad_offset'):
        best = None
        for start, left in starts.items():
            for end, right in ends.items():
                if kind == 'center_2um' and max(left, right) > .002:
                    continue
                steps = _shortest(graph, start, end)
                widths = [s.widthMil for s in steps if s.kind == 'trace']
                if not widths:
                    continue
                score = (sum(s.planarLengthMil for s in steps)*MIL_MM, len(steps)-len(widths))
                if best is None or score < best[0]:
                    best = score, steps, min(widths), left, right
        if best:
            (length, changes), steps, width, left, right = best
            return dict(status='candidate' if kind == 'in_pad_offset' else 'center_tolerance', kind=kind,
                        planarMm=round(length, 7), viaTransitions=changes, offsetsMm=[left, right],
                        minWidthMm=round(width*MIL_MM, 7), orderedIds=[s.id for s in steps[:MAX_STEPS]],
                        truncated=len(steps)>MAX_STEPS), steps
    return dict(status='unknown', reason='未追到显式线链，不等于断路'), []


def decoupling(board, pairs, pads, faces, drills):
    require(pairs and 1 <= len(pairs) <= 16 and faces.keys() == SIDES.keys(), '需指定配对及双面铜图')
    try:
        topology = Topology(faces, drills)
        stats = topology.stats
    except Exception as error:
        topology = None
        stats = dict(status='unchecked', reason=reason(error))
    graphs = graphs_for(board, {leg.net for pair in pairs for leg in (pair.supply, pair.ground)})

    def leg(a, b):
        try:
            chain, _ = trace_chain(graphs[a.net], a, b, faces)
        except Exception as error:
            chain = dict(status='unchecked', reason=reason(error))
        return dict(start=a.label, end=b.label, net=a.net, sides=[SIDES[a.side], SIDES[b.side]],
                    projectionMm=round(a.point.distance(b.point), 7), chain=chain,
                    copperTopology=topology.route(a, b) if topology else stats)

    rows = []
    for i, pair in enumerate(pairs):
        try:
            supply, ground = endpoints(pair, pads)
            rows.append(dict(index=i, status='geometry_only', supply=leg(*supply), ground=leg(*ground)))
        except ValueError as error:
            rows.append(dict(index=i, status='unchecked', reason=reason(error)))
    return dict(status='partial' if any(r['status']=='geometry_only' for r in rows) else 'unchecked',
                rows=rows, postDrill=stats, electricalConnectivityVerified=False,
                method='配对与引脚功能由调用方确认。同网直线共端及普通过孔，先查实际铜盘内距中心不超过 0.002 mm 的端点，另列偏心候选。'
                       '平面长不含盘内偏移及孔深。扣孔铜区最少镀孔数独立计算，不代表电流、阻抗或回路电感。')
