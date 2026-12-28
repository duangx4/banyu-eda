"""Screen saved top-side pad geometry, footprint strokes and track endpoints."""
from collections import Counter, defaultdict
from math import hypot, isfinite

from shapely import LineString, Point, STRtree, affinity

from ..core.values import MIL_MM, require
from ..easyeda.board import xy


def _corners(board):
    ends = defaultdict(list)
    for (kind, identifier), row in board.pcb.items():
        if kind != 'LINE' or row['layerId'] not in (1, 2):
            continue
        start = row['startX'], row['startY']
        end = row['endX'], row['endY']
        for point, other in ((start, end), (end, start)):
            key = row['netName'], row['layerId'], point
            ends[key].append((identifier, other[0] - point[0], other[1] - point[1]))
    for (net, layer, point), incident in ends.items():
        if len(incident) != 2:
            continue
        (first, dx, dy), (second, ex, ey) = incident
        if abs(dx * ex + dy * ey) <= 1e-10 * hypot(dx, dy) * hypot(ex, ey):
            yield dict(code='right_angle', level='style', net=net, layer=layer,
                       atMil=list(point), traceIds=[first, second])


def _stroke(row, part):
    path = row.get('path') or []
    width = row.get('width')
    if (len(path) < 5 or len(path) % 2 != 1 or path[2] != 'L' or
            type(width) not in (int, float) or not isfinite(width) or width <= 0):
        return None
    values = path[:2] + path[3:]
    if not all(type(value) in (int, float) and isfinite(value) for value in values):
        return None
    points = [xy(*pair) for pair in zip(values[::2], values[1::2], strict=True)]
    line = affinity.rotate(LineString(points), -part['angle'], origin=(0, 0))
    return affinity.translate(line, part['xMm'], part['yMm']).buffer(width * MIL_MM / 2)


def _pad_index(board, coverage):
    pads, areas = [], []
    for ref, part in board.parts.items():
        master = board.footprints[part['footprint']]
        for identifier, number, net, layer, area in board.pad_primitives(part):
            if layer != 1:
                coverage['skippedThroughPads'] += 1
                continue
            raw = master['PAD', identifier]
            shape = raw['defaultPad']
            if shape['padType'] not in ('RECT', 'POLYGON') or shape.get('radius'):
                coverage['skippedPadShapes'] += 1
                continue
            pads.append(dict(ref=ref, pin=number, padId=identifier, net=net))
            areas.append(area)
    coverage['checkedSmdPads'] = len(pads)
    return pads, STRtree(areas)


def _overlaps(board, coverage):
    pads, index = _pad_index(board, coverage)
    for (kind, identifier), row in board.pcb.items():
        if kind != 'VIA':
            continue
        coverage['checkedVias'] += 1
        center = Point(xy(row['centerX'], row['centerY']))
        radius = row['holeDiameter'] * MIL_MM / 2
        for pos in sorted(index.query(center.buffer(radius))):
            if radius - center.distance(index.geometries[pos]) > 1e-9:
                yield dict(code='via_drill_on_smd', level='process_review', pad=pads[pos],
                           viaId=identifier, viaNet=row['netName'], holeMil=row['holeDiameter'],
                           atMil=[row['centerX'], row['centerY']])
    for ref, part in board.parts.items():
        hits = {}
        for (kind, identifier), row in board.footprints[part['footprint']].items():
            if row.get('layerId') != 3:
                continue
            stroke = _stroke(row, part) if kind == 'POLY' else None
            if stroke is None:
                coverage['skippedSilkPrimitives'] += 1
                continue
            coverage['checkedSilkPolylines'] += 1
            for pos in sorted(index.query(stroke)):
                pad = pads[pos]
                if pad['ref'] == ref:
                    continue
                overlap = stroke.intersection(index.geometries[pos])
                if overlap.area > 1e-10:
                    point = overlap.representative_point()
                    hit = hits.setdefault(pos, dict(code='footprint_silk_on_smd', level='process_review',
                                          silkRef=ref, silkIds=[], pad=pad,
                                          atMil=[round(point.x / MIL_MM, 4), round(-point.y / MIL_MM, 4)]))
                    hit['silkIds'].append(identifier)
        yield from hits.values()


def screen(board, offset=0, limit=25):
    require(offset >= 0 and 1 <= limit <= 100, 'offset 应非负，limit 为 1 至 100')
    coverage = dict(checkedVias=0, checkedSilkPolylines=0, skippedSilkPrimitives=0,
                    skippedThroughPads=0, skippedPadShapes=0)
    findings, counts = [], Counter()
    total = 0
    for check in (_overlaps(board, coverage), _corners(board)):
        for row in check:
            counts[row['code']] += 1
            if offset <= total < offset + limit:
                findings.append(row)
            total += 1
    return dict(scope='saved_geometry_only', units='native_epcb2_mil', coverage=coverage,
                total=total, counts=dict(counts), offset=offset, findings=findings,
                nextOffset=offset + limit if offset + limit < total else None,
                action='review_findings' if total else 'review_unchecked_items',
                advice={'via_drill_on_smd': '核对钢网、填孔盖铜工艺，优先把钻孔移出贴片焊盘。',
                        'footprint_silk_on_smd': '拉开器件或调整轮廓，复核顶层丝印与阻焊开窗。',
                        'right_angle': '按布线偏好检查独立直角，可改为 45° 倒角；不是电气判错。'},
                method='顶面普通矩形和直边多边形贴片焊盘的标称铜形，与钻孔圆、其他封装的顶丝印直线笔画求交。'
                       '仅统计顶底同层同网恰有两条直线共享端点的正交角，不推断线中接点。',
                unchecked=['位号与文字笔画、曲线及板级丝印', '阻焊与钢网、焊盘偏移修正、填孔工艺',
                           '原理图图面、参数依据、极性、装配外壳', '连通性、原生 ERC/DRC、实物'],
                applied=False, fabricationApproved=False)
