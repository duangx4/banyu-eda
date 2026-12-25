"""Validate local PCB repair geometry before creating an isolated native copy."""
import math
from collections import Counter

from shapely.geometry import LineString, Point


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def line_info(board, identifier, *, allow_inner=False):
    """Return a saved signal track in mm. Keep the editor's native ID for rechecks."""
    if not isinstance(identifier, str) or not identifier or len(identifier) > 128:
        raise ValueError('需要一个已保存的走线 ID')
    row = board.pcb.get(('LINE', identifier))
    layers = {1, 2}
    if allow_inner:
        import json
        layers.update(json.loads(ident)[1] for (kind, ident), item in board.pcb.items()
                      if kind == 'LAYER' and item['layerType'] == 'SIGNAL' and item['use'])
    if not row or row.get('layerId') not in layers:
        raise ValueError('该 ID 不是当前 PCB 的受支持信号层线段')
    def point(which):
        return [round(row[which+'X'] * .0254, 6), round(-row[which+'Y'] * .0254, 6)]
    return dict(id=identifier, net=row['netName'], layer=row['layerId'],
                start=point('start'), end=point('end'), widthMm=round(row['width'] * .0254, 6),
                locked=row.get('locked') is not False, grouped=bool(row.get('groupId') or row.get('partitionId')))


def _replacement(board, item):
    if (board is None or not isinstance(item, dict)
            or set(item) != {'id', 'net', 'layer', 'points'}):
        raise ValueError('replaceLine 需要 id、net、layer 和完整的折线 points')
    original = line_info(board, item['id'])
    if (original['locked'] or original['grouped'] or item['net'] != original['net']
            or type(item['layer']) is not int or item['layer'] != original['layer']):
        raise ValueError('不能替换锁定或分组线段，也不能改变原网络或层号')
    pts = item['points']
    if (not isinstance(pts, list) or not 3 <= len(pts) <= 25
            or any(not isinstance(p, list) or len(p) != 2
                   or not all(_finite_number(v) and abs(v) <= 1000 for v in p) for p in pts)):
        raise ValueError('替换折线需要 3 至 25 个有效毫米坐标点')
    if (math.dist(pts[0], original['start']) > .00001 or math.dist(pts[-1], original['end']) > .00001
            or not LineString(pts).is_simple):
        raise ValueError('替换折线必须保留原线段起止点且不得自交')
    pts = [original['start'], *pts[1:-1], original['end']]
    old = LineString([pts[0], pts[-1]])
    # Interior tees would be disconnected even with both ends preserved.
    for (kind, ident), row in board.pcb.items():
        if ident == item['id'] or row.get('netName') != original['net']:
            continue
        if kind == 'LINE' and row['layerId'] == original['layer']:
            other = line_info(board, ident)
            contact = old.intersection(LineString([other['start'], other['end']]))
        elif kind == 'VIA':
            point = Point(row['centerX'] * .0254, -row['centerY'] * .0254)
            contact = point if old.distance(point) < .00001 else None
        else:
            continue
        if contact is not None and not contact.is_empty and not old.boundary.buffer(.00001).covers(contact):
            raise ValueError('原线段中间有同网分支，不能作为单段替换')
    return original, [[original['net'], original['layer'], *a, *b, original['widthMm']]
                      for a, b in zip(pts, pts[1:])]


def validate_repairs(repairs, nets, edge, *, board=None):
    """Return a normalized repair payload that stays inside the saved board edge."""
    if not isinstance(repairs, dict) or set(repairs) - {'lines', 'vias', 'drill', 'via', 'replaceLine'}:
        raise ValueError('修复参数字段不受支持')

    lines, vias = repairs.get('lines', []), repairs.get('vias', [])
    if not isinstance(lines, list) or not isinstance(vias, list):
        raise ValueError('线段和过孔必须使用数组')
    original = None
    if 'replaceLine' in repairs:
        original, segments = _replacement(board, repairs['replaceLine'])
        lines = lines + segments
    if not 1 <= len(lines) + len(vias) <= 24:
        raise ValueError('线段和过孔总数必须在 1 到 24 之间')
    if (edge is None or edge.is_empty or not edge.is_valid
            or edge.geom_type not in ('Polygon', 'MultiPolygon')):
        raise ValueError('当前 PCB 板框无效，不能安全校验修复坐标')

    drill, diameter = repairs.get('drill', .3), repairs.get('via', .6)
    if (not _finite_number(drill) or not _finite_number(diameter)
            or not .1 <= drill < diameter <= 2.5):
        raise ValueError('过孔钻孔和外径范围无效')

    clean_lines = []
    for line in lines:
        if not isinstance(line, list) or len(line) != 7:
            raise ValueError('每条线格式为 [net, layer, x1, y1, x2, y2, widthMm]')
        net, layer, x1, y1, x2, y2, width = line
        if not isinstance(net, str) or net not in nets or type(layer) is not int or layer not in (1, 2):
            raise ValueError('线段网络必须存在于当前 PCB，层号仅支持双层板的 1（顶层）或 2（底层）')
        values = (x1, y1, x2, y2, width)
        if not all(_finite_number(value) for value in values):
            raise ValueError('线段坐标和线宽必须是有限数值')
        if (any(abs(value) > 1000 for value in values[:4])
                or not (.05 <= width <= 2.0 and math.hypot(x2 - x1, y2 - y1) >= .05 - 1e-9)):
            raise ValueError('线段尺寸超出安全范围')
        route = LineString(((float(x1), float(y1)), (float(x2), float(y2))))
        inset = edge.buffer(-float(width) / 2)
        if inset.is_empty or not inset.covers(route):
            raise ValueError('线段超出当前板框或贴近板边')
        clean_lines.append([net, layer, x1, y1, x2, y2, width])

    clean_vias = []
    for item in vias:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError('每个过孔格式为 [net, x, y]')
        net, x, y = item
        if (not isinstance(net, str) or net not in nets or not _finite_number(x)
                or not _finite_number(y) or abs(x) > 1000 or abs(y) > 1000):
            raise ValueError('过孔网络或坐标无效')
        point = Point(float(x), float(y))
        inset = edge.buffer(-float(diameter) / 2)
        if inset.is_empty or not inset.covers(point):
            raise ValueError('过孔超出当前板框或贴近板边')
        clean_vias.append([net, x, y])

    result = dict(lines=clean_lines, vias=clean_vias, drill=drill, via=diameter)
    if original:
        result['originalLine'] = original
    return result


def check_saved_geometry(before, after, repair):
    """Check actual copper, including untouched nets. Editors may join collinear runs."""
    from .delivery import copper, group_lines
    from .handoff import inspect_boards
    diff = inspect_boards([before, after])
    if diff['protectedParts']:
        raise ValueError('回读发现器件、焊盘或封装发生了意外变化')
    for kind in ('POLY', 'REGION', 'POUR', 'RULE', 'LAYER_PHYS'):
        def records(board):
            return {key: row for key, row in board.pcb.items() if key[0] == kind}
        if records(before) != records(after):
            raise ValueError('原板约束或铜区边界被更改 ' + kind)
    planned, holes = copper(before)
    actual, vias = copper(after)
    old = repair.get('originalLine')
    if old:
        planned.remove([old['net'], old['layer'], *[round(v, 4) for v in
                        (*old['start'], *old['end'], old['widthMm'])]])
    for net, layer, *values in repair['lines']:
        planned.append([net, layer, *(round(v, 4) for v in values)])
    for net, x, y in repair['vias']:
        holes.append([net, *(round(v, 4) for v in (x, y, repair['drill'], repair['via']))])
    expected, saved = group_lines(planned), group_lines(actual)
    if expected.keys() != saved.keys() or any(not path.equals(saved[k]) for k, path in expected.items()):
        raise ValueError('回读走线与明确指定的线段变化不一致')
    if Counter(map(tuple, holes)) != Counter(map(tuple, vias)):
        raise ValueError('回读过孔与预期变化不一致')
    return dict(changedNets=diff['protected'], tracks=len(actual), vias=len(vias),
                componentsUnchanged=True, otherCopperUnchanged=True)
