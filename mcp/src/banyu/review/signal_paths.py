"""Caller-selected signal legs against the same post-drill copper as the net view."""
from itertools import combinations
from typing import Annotated

from pydantic import Field
import shapely as sh

from ..core.values import MIL_MM, require
from ..easyeda.board import xy
from ..knowledge.exports import reason
from .cam import SIDES
from .decoupling import Leg, graphs_for, trace_chain
from .surfaces import projection, track_projection


SignalPaths = Annotated[list[Leg], Field(
    min_length=1, max_length=16,
    description='同版 native 和 reference_net 下传 1 至 16 段 start、end（位号.脚号）与 net。'
                '同网逐段看 referenceCopper.paths 的双面缺口、线宽投影与换层；串阻两侧、支路及不同接入分列。'
                '同起点异终点的分叉长度看 branchPairs。若传 signal_nets 须包含所查网。')]


def _face(steps, area):
    axes = [sh.LineString([xy(*s.startMil), xy(*s.endMil)]) for s in steps]
    axis = sh.MultiLineString(axes)
    require(axis.is_simple, '所选链同面交叉或重叠，不能确定连续缺口')
    widths = track_projection(((line, s.widthMil) for line, s in zip(axes, steps)), area)
    return dict(**projection(axis, area), **widths)


def _branch_pairs(rows, chains):
    """Measure only the two named chains. Do not assume either branch is unpopulated."""
    pairs = []
    for a, b in combinations(rows, 2):
        if a['net'] != b['net'] or a['start'] != b['start'] or a['end'] == b['end']:
            continue
        indices = [a['index'], b['index']]
        pair = dict(indices=indices, status='unchecked')
        pairs.append(pair)
        if any(i not in chains for i in indices):
            pair['reason'] = '缺链或仅有偏心候选'
            continue
        left, right = (chains[i] for i in indices)
        if (left[0].fromLayer, left[0].startMil) != (right[0].fromLayer, right[0].startMil):
            pair['reason'] = '盘内起点不同'
            continue
        common = 0
        for x, y in zip(left, right):
            if x != y:
                break
            common += 1
        tails = [left[common:], right[common:]]
        nodes = [{(s.toLayer, s.endMil) for s in tail} for tail in tails]
        if not all(tails) or nodes[0] & nodes[1]:
            pair['reason'] = '一条链包含另一条或分开后再次共点'
            continue
        pair.update(status='geometry_only', sharedSteps=common,
                    tails=[dict(index=i, planarMm=round(sum(s.planarLengthMil for s in tail)*MIL_MM, 7),
                                viaTransitions=sum(s.kind == 'via' for s in tail))
                           for i, tail in zip(indices, tails)])
    return dict(count=len(pairs), rows=pairs[:16], truncated=len(pairs)>16,
                method='仅比较同网同起点、不同终点的两条指定链。去掉共同前缀，按原行号列各自余段。'
                       '未排查其他铜接触或分支，不能认定开路、实装或信号质量。')


def signal_paths(board, legs, pads, faces, drills, areas, reference_net, selected):
    require(legs and len(legs) <= 16 and reference_net and reference_net.strip(), '需指定参考网和信号分段')
    require(faces.keys() == areas.keys() == SIDES.keys(), '需双面铜图及两面可归属的参考铜')
    graphs = graphs_for(board, {leg.net for leg in legs})
    refs = {uid: point for uid, (point, net) in drills.vias.items() if net == reference_net}
    ref_ids = sorted(refs)
    tree = sh.STRtree([refs[uid] for uid in ref_ids])

    def transition(step):
        point = drills.vias[step.id][0]
        nearest = None
        if ref_ids:
            uid = ref_ids[min(tree.query_nearest(point))]
            nearest = dict(id=uid, centerDistanceMm=round(point.distance(refs[uid]), 7))
        return dict(id=step.id, fromSide=SIDES[step.fromLayer], toSide=SIDES[step.toLayer],
                    atMm=list(point.coords[0]), nearestReferenceVia=nearest)

    rows, chains = [], {}
    for index, leg in enumerate(legs):
        row = dict(index=index, **leg.model_dump())
        rows.append(row)
        try:
            require(leg.start != leg.end and leg.start in pads and leg.end in pads, '需两个不同且唯一的位号.脚号')
            a, b = pads[leg.start], pads[leg.end]
            require(a.side in SIDES and b.side in SIDES, '仅核对贴片端点')
            require(leg.net in selected and a.net == b.net == leg.net != reference_net, '端点与待查信号网不符')
            chain, steps = trace_chain(graphs[leg.net], a, b, faces)
            require(steps, chain.get('reason', '缺少显式线链'))
            require(not chain['truncated'], '线链超限，未作局部截断测量')
            sides = {}
            for side, name in SIDES.items():
                traces = [s for s in steps if s.kind == 'trace' and s.fromLayer == side]
                if traces:
                    sides[name] = _face(traces, areas[side])
            switches = [transition(s) for s in steps if s.kind == 'via']
            others = sorted(uid for uid, (_, net) in drills.vias.items() if net == leg.net
                            and uid not in chain['orderedIds'])
            row.update(status='candidate' if chain['kind']=='in_pad_offset' else 'geometry_only',
                       chain=chain, bySignalSide=sides, transitions=switches,
                       offPathViaCount=len(others), offPathViaIds=others[:16],
                       outsideMm=round(sum(v['outsideMm'] for v in sides.values()), 5))
            if chain['kind'] == 'center_2um':
                chains[index] = steps
        except Exception as error:
            row.update(status='unchecked', reason=reason(error))
    statuses = {row['status'] for row in rows}
    return dict(status='unchecked' if statuses == {'unchecked'} else
                'geometry_only' if statuses == {'geometry_only'} else 'partial', rows=rows,
                branchPairs=_branch_pairs(rows, chains), referenceNet=reference_net, electricalConnectivityVerified=False,
                method='逐项选同网显式共端直线和普通过孔的最短平面链，优先实际铜盘内距中心不超过 0.002 mm 的端点，偏心仅候选。'
                       '分面中心线与名义线宽圆头投影取并，对照另一面扣孔参考铜。mm，Y 向下。未计盘内偏移、孔深及器件内部。'
                       '同网链外孔未必是支路；最近参考网过孔仅给中心距，不确认连接。各项可重合，不跨网推断，'
                       '不证明导通、实际回流、阻抗或 EMI。')
