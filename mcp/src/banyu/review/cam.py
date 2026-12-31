"""Same-export two-layer geometry. All coordinates here are mm, Y down."""
from collections import Counter
from dataclasses import dataclass
import json
import math
import re

import shapely as sh
from shapely import affinity
from shapely.geometry import Point, LineString

from ..core.values import MIL_MM, require
from ..easyeda.board import place_geometry, xy
from ..knowledge.checks import HRO
from ..knowledge.exports import PROBE, unique
from ..knowledge.fabrication import copper, drill_paths
from ..knowledge.manufacturing import NPTH, PTH, VIA
from ..knowledge.silk import layer

SIDES = {1: 'top', 2: 'bottom'}
SUFFIX = {'L': 'Layer', 'O': 'SilkscreenLayer', 'S': 'SolderMaskLayer', 'P': 'PasteMaskLayer'}


def surface(art, side, kind):
    key = 'G' + SIDES[side][0].upper() + kind
    raw = art.get(key, b'')
    title = ('G04 Layer: ' + SIDES[side].title() + SUFFIX[kind] + '*').encode()
    require(raw.startswith(title) and raw.count(b'G04 Layer: ') == 1 and b'%MOMM*%' in raw
            and b'%FSLAX45Y45*%' in raw and raw.rstrip().endswith(b'M02*'), key + ' 缺层、面别或格式不符')
    return raw


def shapes(raw):
    return [affinity.scale(p, 1, -1, origin=(0, 0)) for p in layer(raw)]


def one(indices, message):
    require(len(indices) == 1, message)
    return int(indices[0])


@dataclass(frozen=True)
class Pad:
    ref: str
    pin: str
    net: str
    side: int
    point: Point
    raw: dict
    part: dict

    @property
    def label(self):
        return self.ref + '.' + self.pin


def pads_of(board):
    pads = {}
    for ref, part in board.parts.items():
        for ident, pin, net, side, _ in board.pad_primitives(part):
            raw = board.footprints[part['footprint']]['PAD', ident]
            center = place_geometry(Point(xy(raw['centerX'], raw['centerY'])), part)
            pad = Pad(ref, pin, net, side, center, raw, part)
            require(pin and pad.label not in pads, '焊盘脚号缺失或不唯一')
            pads[pad.label] = pad
    require(0 < len(pads) == len(board.nets) <= 4096, '焊盘与网络记录不一致或超限')
    return pads


def mapped(polygons, pads, *, optional_through=False):
    """One exported object per pad; split, merged or orphan apertures need separate review."""
    tree = sh.STRtree(polygons)
    seen, result = set(), {}
    for name, pad in pads.items():
        hits = tree.query(pad.point, predicate='covered_by')
        if not len(hits) and optional_through and pad.side == 12:
            continue
        i = one(hits, '焊盘中心与同面开口或铜盘不能一一对应')
        require(i not in seen, '多个焊盘共用同一图元')
        seen.add(i)
        result[name] = polygons[i]
    require(len(seen) == len(polygons), '存在未归属图元')
    return result


def slot_axis(pad, path):
    raw, part = pad.raw, pad.part
    hole = raw['hole']
    local = raw['padAngle'] + raw['relativeAngle'] + (90 if hole['height'] > hole['width'] else 0)
    expected = part['angle'] + (local if part['layer'] == 1 else -local)
    (x, y), (u, v) = path.coords
    axis = math.degrees(math.atan2(y-v, u-x)) % 180
    require(path.length > 0 and abs((axis-expected+90) % 180-90) < .001, '固定槽轴向不符')
    return axis


def hole_table(art, name):
    require(name in art and (';Layer: ' + name[6:-4]).encode() in art[name].splitlines(),
            '缺孔表或表头不符 ' + name)
    paths = drill_paths(art[name], name != NPTH)
    require(0 < len(paths) <= 4096, '孔表为空或超限')
    return paths


class Drills:
    def __init__(self, board, art, pads, unknown):
        layers = [v['layerId'] for (k, _), v in board.pcb.items() if k == 'LAYER'
                  and v.get('use') and v['layerType'] in ('TOP', 'BOTTOM', 'SIGNAL', 'PLANE')]
        require(sorted(layers) == [1, 2] and not unknown and not any(
            re.fullmatch(r'G(?:P|L)?\d+L?', key) for key in art), '未知孔表或非双层铜')
        main, npth = hole_table(art, PTH), hole_table(art, NPTH)
        via = hole_table(art, VIA) if VIA in art else []
        require(len(main)+len(npth) <= 4096 and len({p.centroid.wkb for p, _ in main+npth}) == len(main)+len(npth),
                '重复孔或孔数超限')
        require(all(isinstance(p, Point) for p, _ in via) and Counter(via) <= Counter(main), '过孔表非主表子集')
        centers = sh.STRtree([p.centroid for p, _ in main])
        used, via_indices = set(), set()
        self.barrels, self.slots, self.vias = {}, {}, {}

        def locate(point, width, length, slot=False):
            i = one(centers.query(point, predicate='dwithin', distance=.002), '镀孔中心不唯一')
            path, diameter = main[i]
            require(i not in used and isinstance(path, LineString) == slot and abs(width-diameter) < .002
                    and abs(length-diameter-path.length) < .002, '镀孔重复、孔型或尺寸不符')
            used.add(i)
            return i

        for (kind, uid), row in board.pcb.items():
            if kind != 'VIA':
                continue
            require(row['viaType'] == 'NORMAL' and 0 < row['holeDiameter'] < row['viaDiameter']
                    and row['netName'].strip(), '未知过孔或网络')
            point = Point(xy(row['centerX'], row['centerY']))
            diameter = row['holeDiameter'] * MIL_MM
            i = locate(point, diameter, diameter)
            require(point.distance(main[i][0]) < .001 and abs(main[i][1]-diameter) < .001, '过孔与保存版不符')
            via_indices.add(i)
            self.vias[uid] = (point, row['netName'])
            self.barrels[i] = ('via:' + uid, row['netName'])
        if VIA in art:
            require(Counter(via) == Counter(main[i] for i in via_indices), '过孔表与保存版不符')
        for label, pad in pads.items():
            if pad.side != 12:
                continue
            h = pad.raw['hole']
            slot = h['holeType'] == 'SLOT'
            w, length = sorted((h['width']*MIL_MM, h['height']*MIL_MM))
            require(pad.raw['plated'] is True and w > 0 and (w < length if slot else
                    h['holeType'] == 'ROUND' and w == length), '未支持的通孔焊盘')
            i = locate(pad.point, w, length, slot)
            self.barrels[i] = (label, pad.net)
            if slot:
                path, dia = main[i]
                self.slots[label] = dict(axisDeg=slot_axis(pad, path), camMm=[dia, dia+path.length],
                                         libraryMm=[w, length], centerErrorMm=pad.point.distance(path.centroid))
        require(len(used) == len(main), '未归属镀孔')
        expected = []
        for part in board.parts.values():
            for (kind, _), item in board.footprints[part['footprint']].items():
                if kind == 'FILL' and item['layerId'] == 12:
                    (circle,) = item['path']
                    tag, x, y, r = circle
                    require(tag == 'CIRCLE', '未知非镀孔形状')
                    expected.append((place_geometry(Point(xy(x, y)), part), 2*r*MIL_MM))
        for (kind, _), row in board.pcb.items():
            if kind == 'PAD':
                require(row['plated'] is False and row['hole']['holeType'] == 'ROUND', '未支持的独立孔')
                expected.append((Point(xy(row['centerX'], row['centerY'])), row['hole']['width']*MIL_MM))
        np_tree = sh.STRtree([p for p, _ in npth])
        hits = set()
        for point, size in expected:
            i = one(np_tree.query(point, predicate='dwithin', distance=.001), '非镀孔中心不唯一')
            require(i not in hits and abs(npth[i][1]-size) < .001, '非镀孔重复或尺寸不符')
            hits.add(i)
        require(len(hits) == len(npth), '非镀孔未归属')
        self.holes = [p.buffer(d/2, 96) for p, d in main+npth]
        self.cut = sh.union_all(self.holes)
        self.via_cut = sh.union_all([self.holes[i] for i in sorted(via_indices)])
        self.slot_cut = sh.union_all([self.holes[i] for i, (p, _) in enumerate(main) if isinstance(p, LineString)])
        self.counts = dict(pth=len(main), npth=len(npth), vias=len(via_indices), slots=len(self.slots),
                           viaTable=VIA in art)


class Face:
    def __init__(self, art, side, pads):
        self.side = side
        self.pads = {k: p for k, p in pads.items() if p.side in (side, 12)}
        raw = surface(art, side, 'L')
        marks = (b'G04 Copper Start*', b'G04 Pad Start*', b'G04 Pad End*')
        require(all(raw.count(mark) == 1 for mark in marks), '原生焊盘块不唯一')
        header, body = raw.split(marks[0])
        block = body.split(marks[1])[1].split(marks[2])[0]
        self.flashes = mapped(shapes(header + block + b'M02*'), self.pads)
        self.regions, self.normalized = copper(raw)
        self.copper = sh.union_all(self.regions)


def fixed_slots(board, ref, identity, art, pads, drills):
    require(identity == HRO and board.parts[ref]['layer'] == 1 and board.parts[ref]['angle'] in (0, 90, 180, 270)
            and board.pcb['COMPONENT', board.parts[ref]['id']].get('pinSwap') is False, '型号、安装面、旋转或换脚未核实')
    require(PROBE in art, '缺飞针表')
    probe = json.loads(art[PROBE], object_pairs_hook=unique)['pins']
    fields = 'PIN_NO PIN_NAME PIN_X PIN_Y LAYER PIN_TYPE NET_NAME NET_TYPE PAD_SHAPE PAD_SIZEX PAD_SIZEY HOLE_SIZE HOLE_LEN PAD_ANGLE'
    require(probe['fields'] == fields.split(), '飞针表格式不符')
    recommended = {'1': 1.70, '2': 1.40, '3': 1.40, '4': 1.70}
    terminals = {p.pin: p for p in pads.values() if p.ref == ref and p.side == 12}
    require(terminals.keys() == recommended.keys() and len({p.net for p in terminals.values()}) == 1,
            '固定槽脚号或网络不一致')
    rows = []
    for pin, length in recommended.items():
        pad = terminals[pin]
        require(pad.label in drills.slots and pad.net.strip(), '未核实固定槽或网络')
        slot = drills.slots[pad.label]
        found = [r for r in probe['rows'] if r[1] == ref + '_' + pin]
        require(len(found) in (1, 2) and all(r[1:] == found[0][1:] for r in found), '飞针脚号缺失或冲突')
        r = found[0]
        require(r[4:7] == ['T', 'DIP', pad.net] and r[13] % 180 == pad.part['angle'] % 180
                and Point(xy(r[2], r[3])).distance(pad.point) < .002
                and all(abs(v*MIL_MM-c) < .002 for v, c in zip(r[11:13], slot['camMm'], strict=True)),
                '飞针表与固定槽不符')
        nominal = [.60, length]
        rows.append(dict(pin=pin, **slot, drawingMm=nominal,
                         deltaMm=[round(a-b, 6) for a, b in zip(slot['camMm'], nominal)]))
    return dict(status='geometry_only', rows=rows, finishedHoleVerified=False,
                scope='元件面推荐图标称宽和总长，轴角为顶视逆时针；不判成品公差与实配')
