"""Nominal mask, stencil and opposite-side reference projections."""
from collections import defaultdict

import shapely as sh
from shapely.geometry import LineString

from ..core.values import MIL_MM, require
from ..easyeda.board import xy
from .cam import SIDES, mapped, one, shapes, surface


def _minimum_gap(objects):
    if len(objects) < 2:
        return None
    tree = sh.STRtree(objects)
    # Include identical openings as zero distance before excluding self matches.
    if any(len(tree.query(p, predicate='intersects')) > 1 for p in objects):
        return 0.0
    _, distances = tree.query_nearest(objects, exclusive=True, return_distance=True)
    return round(float(distances.min()), 7)


def stencil(art, face, drills):
    masks = mapped(shapes(surface(art, face.side, 'S')), face.pads)
    paste = mapped(shapes(surface(art, face.side, 'P')), face.pads, optional_through=True)
    openings = sh.union_all(list(masks.values()))
    deposits = sh.union_all(list(paste.values()))
    over = deposits.intersection(drills.cut)
    outside = [(name, p.difference(masks[name]).area) for name, p in paste.items()]
    own = [(name, area) for name, area in outside if area > 1e-8]
    off = deposits.difference(face.copper)
    details = []
    for name, shape in paste.items():
        overflow = shape.intersection(off).area
        hole = shape.intersection(drills.cut).area
        if max(overflow, hole) > 1e-8:
            details.append(dict(pad=name, overDrillMm2=round(hole, 8), offArtworkMm2=round(overflow, 8)))
    details.sort(key=lambda row: (-row['overDrillMm2'], -row['offArtworkMm2'], row['pad']))
    return dict(status='geometry_only', smd=sum(p.side != 12 for p in face.pads.values()),
                mask=len(masks), paste=len(paste), pasteAreaMm2=round(deposits.area, 8),
                offArtworkMm2=round(off.area, 8), overSlotsMm2=round(deposits.intersection(drills.slot_cut).area, 8),
                overHolesMm2=round(over.area, 8), overRoundHolesMm2=round(over.difference(drills.slot_cut).area, 8),
                overViaMm2=round(deposits.intersection(drills.via_cut).area, 8),
                viaGapMm=None if not drills.vias else round(deposits.distance(drills.via_cut), 7),
                maskViaGapMm=None if not drills.vias else round(openings.distance(drills.via_cut), 7),
                pasteGapMm=_minimum_gap(list(paste.values())), maskBridgeMm=_minimum_gap(list(masks.values())),
                beyondMaskMm2=round(deposits.difference(openings).area, 8),
                beyondOwnMaskCount=len(own), beyondOwnMaskExamples=[dict(pad=k, areaMm2=round(v, 8)) for k,v in own[:8]],
                affectedPads=len(details), examples=details[:12], truncated=len(details)>12 or len(own)>8,
                scope='每焊盘单开口，通孔钢网可省；超铜按未扣孔铜图，孔投影另计。未验证套印、锡量、工艺或成品孔。')


def claim(owners, key, net, label):
    # Unnamed pads must not validate a short between two otherwise unrelated NCs.
    token = net if net else (label,)
    require(owners.setdefault(key, token) == token, '铜区混网，无法唯一归属')


def projection(axis, area):
    gap = axis.difference(area)
    gaps = sorted(sh.get_parts(sh.line_merge(gap)), key=lambda g: -g.length)
    return dict(lengthMm=round(axis.length, 5), outsideMm=round(gap.length, 5),
                coveredMm=round(axis.length-gap.length, 5), gapCount=len(gaps),
                largestGaps=[dict(lengthMm=round(g.length, 5), boundsMm=list(g.bounds)) for g in gaps[:4]])


def track_projection(segments, area):
    """Use each line's own width and count shared ends and overlapping branches once."""
    tracks = sh.union_all([axis.buffer(width*MIL_MM/2, 32) for axis, width in segments])
    return dict(trackMm2=round(tracks.area, 7),
                outsideTrackMm2=round(tracks.difference(area).area, 7))


def reference(board, face, drills, net, selected, areas=None):
    require(net and net.strip() and selected and len(selected) <= 16 and net not in selected and
            all(n.strip() for n in selected) and len(set(selected)) == len(selected), '需指定参考网与互异的待查信号网')
    signal_side = 3-face.side
    tree = sh.STRtree(face.regions)
    seeds = [(p.point, p.net, k) for k, p in face.pads.items()]
    seeds.extend((point, name, uid) for uid, (point, name) in drills.vias.items())
    owners = {}
    for p, name, label in seeds:
        i = one(tree.query(p, predicate='covered_by'), '种子未落入唯一铜区')
        claim(owners, i, name, label)
    hits = [face.regions[i] for i, value in owners.items() if value == net]
    require(hits, '该面无参考网种子')
    area = sh.union_all(hits).difference(drills.cut)
    require(not area.is_empty, '扣孔后无可用参考铜')
    traces = defaultdict(list)
    for (kind, _), t in board.pcb.items():
        if kind == 'LINE' and t['layerId'] == signal_side and t['netName'] in selected:
            line = LineString([xy(t['startX'], t['startY']), xy(t['endX'], t['endY'])])
            traces[t['netName']].append((line, t['width']))
    rows = []
    for name in selected:
        if not traces[name]:
            rows.append(dict(net=name, status='unchecked', reason='无该网本面直线'))
            continue
        axis = sh.union_all([line for line, _ in traces[name]])
        stats = projection(axis, area)
        stats.update(track_projection(traces[name], area))
        rows.append(dict(net=name, status='measured', **stats, **{SIDES[signal_side]+'LengthMm': stats['lengthMm']}))
    if areas is not None:
        areas[signal_side] = area
    return dict(status='geometry_only', signalSide=SIDES[signal_side], referenceSide=SIDES[face.side],
                referenceNet=net, normalizedRegions=face.normalized, seedCount=sum(n == net for _, n, _ in seeds),
                unseeded=len(face.regions)-len(owners), regionsBefore=len(hits), regionsAfter=len(sh.get_parts(area)),
                areaMm2=round(area.area, 7), rows=rows,
                method='同面同网直线中心线、各自名义线宽圆头投影分别取并，含支路。对面铜按焊盘和过孔种子归属，扣除全部孔槽。mm、mm²，Y 向下。',
                unchecked=['真实回流、阻抗及 EMI', '未命中种子的铜区、电气连通与扣孔后孤岛归属'])
