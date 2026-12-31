"""Replay saved PCB and embedded footprint logs without editor or routing code."""
from collections import defaultdict
from hashlib import sha256
import json
import math
from math import isfinite

# Initialize native geometry before stdio starts blocking reads on Windows.
from shapely import affinity
from shapely.geometry import Polygon, box

from ..core.values import MIL_MM as MIL, require


def split_record(line, number):
    # An empty body may end at the separator itself, without a terminal pipe.
    head, separator, body = line.rstrip('\r\n').partition('||')
    require(separator and head.strip(), f'原生记录第 {number} 行缺少头部或 || 分隔符')
    return head, body.removesuffix('|')


def documents(data, devices=None):
    # Replay each document's log independently: footprint primitive IDs are local.
    docs = {}
    doc = device = None
    for number, line in enumerate(data.decode('utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        head, body = split_record(line, number)
        meta = json.loads(head)
        kind = meta['type']
        if kind == 'DOCHEAD':
            info = json.loads(body)
            doc = docs.setdefault((info['docType'], info['uuid']), {}) if info['docType'] in ('PCB', 'FOOTPRINT') else None
            device = info['uuid'] if devices is not None and info['docType'] == 'DEVICE' else None
        if device and kind == 'META' and meta.get('id') == 'META':
            devices[device] = json.loads(body).get('attributes') or {} if body else {}
        if doc is None:
            continue
        key = kind, meta.get('id')
        if body:
            doc[key] = json.loads(body)
        else:
            doc.pop(key, None)
    boards = [doc for (kind, _), doc in docs.items() if kind == 'PCB']
    if len(boards) != 1:
        raise ValueError('需要一份只含一块 PCB 的嘉立创原生文件')
    return boards[0], {key: doc for (kind, key), doc in docs.items() if kind == 'FOOTPRINT'}


def xy(x, y):
    if not all(math.isfinite(v) for v in (x, y)):
        raise ValueError('坐标无效')
    return (x * MIL if x else 0.0), (-y * MIL if y else 0.0)


def rectangle_corners(path):
    require(len(path) == 7 and path[0] == 'R' and
            all(type(n) in (float, int) and isfinite(n) and abs(n) < 1e8 for n in path[1:]) and
            path[3] > 0 and path[4] > 0 and path[5] == path[6] == 0,
            '仅支持正尺寸、无旋转、无圆角的 R 矩形')
    _, x, y, w, h, _, _ = path
    return [(x, y), (x + w, y), (x + w, y - h), (x, y - h)]


def outline(path):
    if path and path[0] == 'R':
        poly = Polygon([xy(*p) for p in rectangle_corners(path)])
        require(poly.is_valid and poly.area > 0, '无效矩形')
        return poly
    if len(path) < 9 or path[2] != 'L' or path[:2] != path[-2:]:
        raise ValueError('仅支持单个闭合直线多边形')
    coords = path[:2] + path[3:]
    poly = Polygon([xy(x, y) for x, y in zip(coords[::2], coords[1::2], strict=True)])
    if not poly.is_valid or poly.area <= 0:
        raise ValueError('无效多边形')
    return poly


def board_outline(path):
    """Parse a board boundary or pour extent. Chords stay inside rounded edges."""
    if not path or path[0] != 'R':
        return outline(path)
    require(len(path) == 7 and type(path[6]) in (int, float) and isfinite(path[6]),
            '板框圆角半径无效')
    corners = rectangle_corners([*path[:6], 0])
    radius = path[6]
    require(0 <= 2 * radius <= min(path[3], path[4]), '板框圆角超出尺寸')
    if not radius:
        return outline(path)
    # Direct arc samples also handle a capsule or a circle without a zero-area inset.
    r = radius * MIL
    segments = max(8, math.ceil(math.pi / 4 * math.sqrt(r / 0.0002)))
    require(segments <= 1024, '板框圆角超出近似精度预算')
    points = []
    for i, corner in enumerate(corners):
        x, y = xy(*corner)
        cx = x + (r if i in (0, 3) else -r)
        cy = y + (r if i < 2 else -r)
        for j in range(segments + 1):
            angle = (i + 2 + j / segments) * math.pi / 2
            points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    poly = Polygon(points)
    require(poly.is_valid and poly.area > 0, '圆角板框无效')
    return poly


def place_geometry(shape, part):
    """Reflected local mm -> reflected board mm. Reflect before applying the saved angle."""
    if part.get('layer', 1) == 2:
        shape = affinity.scale(shape, xfact=1, yfact=-1, origin=(0, 0))
    return affinity.translate(affinity.rotate(shape, -part['angle'], (0, 0)), part['xMm'], part['yMm'])


class Layout:
    def __init__(self, data: bytes, *, allow_bottom=False):
        self.digest = sha256(data).hexdigest()
        self.devices = {}
        self.pcb, self.footprints = documents(data, self.devices)
        self.parts, self.nets = {}, {}
        attrs = defaultdict(dict)
        edges = []
        for (kind, ident), row in self.pcb.items():
            if kind == 'ATTR' and row['key'] in ('Footprint', 'Designator'):
                target = attrs[row['parentId']]
                if row['key'] in target:
                    raise ValueError('器件属性重复')
                target[row['key']] = row['value']
            elif kind == 'PAD_NET':
                tag, parent, number, pad = json.loads(ident)
                if tag != kind or (parent, pad) in self.nets:
                    raise ValueError('焊盘网络映射不唯一')
                self.nets[parent, pad] = (str(number), row['padNet'])
            elif kind == 'POLY' and row['layerId'] == 11:
                edges.append(board_outline(row['path']))
        if len(edges) != 1:
            raise ValueError('需要一个明确的直线板框')
        self.edge = edges[0]
        for (kind, ident), row in self.pcb.items():
            if kind != 'COMPONENT':
                continue
            ref, footprint = attrs[ident]['Designator'], attrs[ident]['Footprint']
            if not ref or ref in self.parts or footprint not in self.footprints:
                raise ValueError('位号不唯一或缺少封装 ' + str(ref))
            if (type(row['layerId']) is not int or row['layerId'] not in ((1, 2) if allow_bottom else (1,))
                    or type(row['angle']) not in (float, int) or not math.isfinite(row['angle'])):
                raise ValueError('当前支持顶面安装的器件和通孔焊盘')
            x, y = xy(row['x'], row['y'])
            self.parts[ref] = dict(id=ident, layer=row["layerId"], footprint=footprint, xMm=x, yMm=y, angle=row['angle'] % 360,
                                   locked=bool(row['locked']), grouped=bool(row.get('groupId') or row.get('partitionId')))
        if not self.parts:
            raise ValueError('没有可读取的器件')

    def pad_primitives(self, part):
        """Yield each pad by primitive ID so duplicate displayed pad numbers stay distinct."""
        master = self.footprints[part['footprint']]
        for (kind, ident), pad in master.items():
            if kind != 'PAD':
                continue
            key = part['id'], ident
            if key not in self.nets or self.nets[key][0] != str(pad['num']):
                raise ValueError('原生焊盘及网络映射不匹配')
            number, net = self.nets[key]
            if pad['layerId'] not in (1, 12) or pad.get('specialPad'):
                raise ValueError('当前不支持此焊盘层或特殊焊盘')
            local = pad['defaultPad']
            cx, cy = xy(pad['centerX'], pad['centerY'])
            if local['padType'] == 'POLYGON':
                shape = outline(local['path'])
            elif local['padType'] in ('RECT', 'ELLIPSE', 'OVAL') and min(local['width'], local['height']) > 0:
                w, h = local['width'] * MIL / 2, local['height'] * MIL / 2
                shape = affinity.rotate(box(cx-w, cy-h, cx+w, cy+h), -pad['padAngle'], (cx, cy))
            else:
                raise ValueError('不支持的焊盘外形')
            # Flipping the native Y axis also reverses the sign of geometric rotations.
            area = place_geometry(shape, part)
            layer = 12 if pad['layerId'] == 12 else part.get('layer', 1)
            yield ident, number, net, layer, area

    def pads(self, part):
        """Compatibility view for existing layout operations keyed by displayed pad number."""
        for _, number, net, layer, area in self.pad_primitives(part):
            yield number, net, layer, area

    def describe(self, part):
        pads = [dict(pin=no, net=net, layer=layer, xMm=round(area.centroid.x, 6), yMm=round(area.centroid.y, 6))
                for no, net, layer, area in self.pads(part)]
        if not pads:
            raise ValueError('器件缺少焊盘')
        return dict(**({'layer': 2} if part.get('layer') == 2 else {}), xMm=round(part['xMm'], 6), yMm=round(part['yMm'], 6), angle=part['angle'],
                    footprint=self.footprints[part['footprint']]['META', 'META']['title'],
                    locked=part['locked'], grouped=part['grouped'], pads=pads)

    def inventory(self, ref=None):
        if ref and ref not in self.parts:
            raise ValueError('找不到器件 ' + ref)
        return dict(boardBoundsMm=[round(v, 5) for v in self.edge.bounds], components=len(self.parts),
                    parts={key: self.describe(self.parts[key]) for key in ([ref] if ref else sorted(self.parts))})

def validate_observation(board, *, allow_keepouts=False):
    signal_layers = {1, 2}
    signal_layers.update(json.loads(ident)[1] for (kind, ident), row in board.pcb.items()
                             if kind == 'LAYER' and row['layerType'] == 'SIGNAL' and row['use'])
    for (kind,_),row in board.pcb.items():
        if kind=='LAYER' and row['layerType'] in ('SIGNAL','PLANE','INTERNAL'):
            require(not row['use'] or (row['layerType']=='SIGNAL'), '不支持启用内层的 PCB')
        if kind in ('LINE','VIA'):
            require(isinstance(row['netName'],str) and row['netName'].strip(), '需要带网络的线孔')
            fields = ('startX','startY','endX','endY','width') if kind=='LINE' else ('centerX','centerY','holeDiameter','viaDiameter')
            require(all(type(row[k]) in (float,int) and isfinite(row[k]) and abs(row[k])<1e8 for k in fields), '线孔数据无效')
        if kind=='LINE':
            require(row['layerId'] in signal_layers and round(row['width']*MIL,4)>0, '仅支持双层带网络的直线')
            require(any(round(row['start'+k]*MIL,4)!=round(row['end'+k]*MIL,4) for k in 'XY'),'走线长度不足')
        if kind=='VIA':
            require(row['viaType']=='NORMAL' and 0<row['holeDiameter']<row['viaDiameter'], '仅支持普通带网络过孔')
        if kind=='POLY':
            require(row['layerId'] not in signal_layers,'不支持铜层折线')
        if allow_keepouts and (kind == 'FILL' or
                               (kind == 'REGION' and row.get('regionType') == 'PROHIBIT')):
            paths = row.get('path')
            require(type(row.get('layerId')) is int and row['layerId'] in signal_layers
                    and isinstance(paths, list) and len(paths) == 1 and isinstance(paths[0], list),
                    '只读铜块与禁布区需要单层单路径')
            if kind == 'REGION':
                require(row.get('prohibitType') in (['TRACK'], ['COPPER']),
                        '只读禁布区仅支持单项 TRACK 或 COPPER')
            else:
                require(row.get('fillStyle') == 'SOLID' and row.get('isBridgingCopper') is False
                        and row.get('networkList') == [] and isinstance(row.get('netName'), str)
                        and row['netName'].strip() and type(row.get('width')) in (int, float)
                        and 0 < row['width'] < 1e8, '只读铜块仅支持单网非桥接实心填充')
            path = paths[0]
            require(path and (path[0] == 'R' or all(
                type(v) in (float, int) and isfinite(v) and abs(v) < 1e8
                for v in path[:2] + path[3:])), '铜块或禁布区路径坐标无效')
            outline(path)
            continue
        if kind == 'REGION' and row.get('regionType') == 'CONSTRAINT':
            require(row.get('layerId') in signal_layers and row.get('path'), '约束区域缺少层或路径')
            continue
        if kind == 'PAD':
            pad, hole = row.get('defaultPad') or {}, row.get('hole') or {}
            values = [row.get('centerX'), row.get('centerY'), hole.get('width')]
            require(all(type(v) in (int,float) and isfinite(v) and abs(v)<1e8 for v in values)
                    and row.get('layerId') == 12 and row.get('plated') is False and not row.get('netName')
                    and not row.get('specialPad') and not row.get('padOffsetX') and not row.get('padOffsetY')
                    and pad.get('padType') == 'ELLIPSE' and hole.get('holeType') == 'ROUND'
                    and 0 < hole['width'] == hole.get('height') == pad.get('width') == pad.get('height'),
                    '只读独立 PAD 仅支持无网络的同心圆形非金属化孔')
            continue
        require(kind not in ('ARC','FILL','TRACK','PAD','REGION'), '存在不支持的布线图元 '+kind)


def line_info(board, identifier, *, allow_inner=False):
    """Return a saved signal track in mm. Keep the editor's native ID for rechecks."""
    if not isinstance(identifier, str) or not identifier or len(identifier) > 128:
        raise ValueError('需要一个已保存的走线 ID')
    row = board.pcb.get(('LINE', identifier))
    layers = {1, 2}
    if allow_inner:
        layers.update(json.loads(ident)[1] for (kind, ident), item in board.pcb.items()
                      if kind == 'LAYER' and item['layerType'] == 'SIGNAL' and item['use'])
    if not row or row.get('layerId') not in layers:
        raise ValueError('该 ID 不是当前 PCB 的受支持信号层线段')
    def point(which):
        return [round(row[which+'X'] * MIL, 6), round(-row[which+'Y'] * MIL, 6)]
    return dict(id=identifier, net=row['netName'], layer=row['layerId'],
                start=point('start'), end=point('end'), widthMm=round(row['width'] * MIL, 6),
                locked=row.get('locked') is not False, grouped=bool(row.get('groupId') or row.get('partitionId')))
