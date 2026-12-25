"""Layout tools for a single native EasyEDA Pro PCB. No project catalogue required."""
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import unicodedata
import pcb_spacing

MIL = .0254
TOOLS = {
    'layout': '读取当前板框、器件、锁定状态和焊盘网络。',
    'move': '按本机已指定的位号、相对位移或旋转角度预览布局，须先读取布局。',
    'impact': '检查预览位置的封装、焊盘、板边和受影响网络。移动时须先预览。',
    'spacing': '读取布局后检查器件封装外形到其他封装、焊盘和板边的净距。',
}


def intent(request):
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', request)).upper().rstrip('。!?')
    ref = r'([A-Z][A-Z0-9_]*\d[A-Z]?)'
    prefix = r'(?:请|帮我|只读|预览|查看|检查|看看|读取|一下|把|将|PCB|,)*'
    match = re.fullmatch(prefix + ref + r'?(?:的)?(?:全板)?(?:装配|实体|封装|器件|机械|外壳)?(?:间距|净距|干涉|贴得太近|贴太近)',text)
    if match:
        return 'ready',dict(checks=['layout','spacing'],ref=match[1])
    match = re.fullmatch(prefix + ref + r'?(?:的)?(?:布局|位置|坐标|焊盘|周边冲突|间距|干涉|影响)', text)
    if match:
        checks = ['layout']
        if text.endswith(('冲突', '间距', '干涉', '影响')):
            if not match[1]:
                return 'clarify', '请指定要检查周边的一个器件位号。'
            checks.append('impact')
        return 'ready', dict(checks=checks, ref=match[1])
    shift = r'(?:(?:向|往)?([左右上下])(?:平移|移动|移)?(\d+(?:\.\d+)?|\.\d+)(?:MM|毫米))?'
    turn = r'(?:(逆时针|顺时针)?(?:旋转|转动|转)(90|180|270)(?:°|度))?'
    match = re.fullmatch(prefix + ref + shift + ',?' + turn, text)
    if not match or not (match[2] or match[5]) or (match[5] in ('90', '270') and not match[4]):
        return 'clarify', '请给出一个位号、方向和距离或旋转角度，例如“预览 R4 向右移动 0.2 mm”或“预览 C1 逆时针旋转 90 度”。'
    _, direction, amount, sense, angle = match.groups()
    step = float(amount or 0)
    if amount and (not math.isfinite(step) or step <= 0):
        return 'clarify', '移动距离必须是正数，单位 mm。'
    dx, dy = {None:(0, 0), '左':(-step, 0), '右':(step, 0), '上':(0, -step), '下':(0, step)}[direction]
    return 'ready', dict(checks=['layout', 'move', 'impact'], ref=match[1], dx=dx, dy=dy,
                         turn=int(angle or 0) * (-1 if sense == '顺时针' else 1))


def documents(data):
    # Replay each document's log independently: footprint primitive IDs are local.
    docs = {}
    doc = None
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        head, body = line.removesuffix('|').split('||', 1)
        meta = json.loads(head)
        kind = meta['type']
        if kind == 'DOCHEAD':
            info = json.loads(body)
            doc = docs.setdefault((info['docType'], info['uuid']), {}) if info['docType'] in ('PCB', 'FOOTPRINT') else None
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
    return x * MIL, -y * MIL


def outline(path):
    from shapely.geometry import Polygon
    if len(path) < 9 or path[2] != 'L' or path[:2] != path[-2:]:
        raise ValueError('仅支持单个闭合直线多边形')
    coords = path[:2] + path[3:]
    poly = Polygon([xy(x, y) for x, y in zip(coords[::2], coords[1::2], strict=True)])
    if not poly.is_valid or poly.area <= 0:
        raise ValueError('无效多边形')
    return poly


def at_position(part, dx, dy, turn):
    if part['locked'] or part['grouped']:
        raise ValueError('器件已锁定或属于组合，不能单独移动')
    if (turn not in (-270, -180, -90, 0, 90, 180, 270) or not all(math.isfinite(v) and abs(v) <= 10000 for v in (dx, dy))
            or (not turn and math.hypot(dx, dy) < .00001)):
        raise ValueError('无效位移或旋转')
    return dict(part, xMm=part['xMm'] + dx, yMm=part['yMm'] + dy, angle=(part['angle'] + turn) % 360)


class Layout:
    def __init__(self, path):
        if path.suffix.lower() != '.epcb2' or not path.is_file():
            raise ValueError('请选择 .epcb2 原生 PCB 文件')
        data = path.read_bytes()
        self.digest = sha256(data).hexdigest()
        self.pcb, self.footprints = documents(data)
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
                edges.append(outline(row['path']))
        if len(edges) != 1:
            raise ValueError('需要一个明确的直线板框')
        self.edge = edges[0]
        for (kind, ident), row in self.pcb.items():
            if kind != 'COMPONENT':
                continue
            ref, footprint = attrs[ident]['Designator'], attrs[ident]['Footprint']
            if not ref or ref in self.parts or footprint not in self.footprints:
                raise ValueError('位号不唯一或缺少封装 ' + str(ref))
            if row['layerId'] != 1 or not math.isfinite(row['angle']):
                raise ValueError('当前支持顶面安装的器件和通孔焊盘')
            x, y = xy(row['x'], row['y'])
            self.parts[ref] = dict(id=ident, footprint=footprint, xMm=x, yMm=y, angle=row['angle'] % 360,
                                   locked=bool(row['locked']), grouped=bool(row.get('groupId') or row.get('partitionId')))
        if not self.parts:
            raise ValueError('没有可读取的器件')

    def pad_primitives(self, part):
        """Yield each pad by primitive ID so duplicate displayed pad numbers stay distinct."""
        from shapely import affinity
        from shapely.geometry import box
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
            area = affinity.translate(affinity.rotate(shape, -part['angle'], (0, 0)), part['xMm'], part['yMm'])
            yield ident, number, net, pad['layerId'], area

    def pads(self, part):
        """Compatibility view for existing layout operations keyed by displayed pad number."""
        for _, number, net, layer, area in self.pad_primitives(part):
            yield number, net, layer, area

    def describe(self, part):
        pads = [dict(pin=no, net=net, layer=layer, xMm=round(area.centroid.x, 6), yMm=round(area.centroid.y, 6))
                for no, net, layer, area in self.pads(part)]
        if not pads:
            raise ValueError('器件缺少焊盘')
        return dict(xMm=round(part['xMm'], 6), yMm=round(part['yMm'], 6), angle=part['angle'],
                    footprint=self.footprints[part['footprint']]['META', 'META']['title'],
                    locked=part['locked'], grouped=part['grouped'], pads=pads)

    def inventory(self, ref=None):
        if ref and ref not in self.parts:
            raise ValueError('找不到器件 ' + ref)
        return dict(boardBoundsMm=[round(v, 5) for v in self.edge.bounds], components=len(self.parts),
                    parts={key: self.describe(self.parts[key]) for key in ([ref] if ref else sorted(self.parts))})

    def obstacles(self, ref):
        from shapely.geometry import LineString, Point
        for other, part in self.parts.items():
            if other != ref:
                for pin, net, layer, area in self.pads(part):
                    yield 'pad', f'{other}.{pin}', net, layer, area
        for (kind, ident), row in self.pcb.items():
            layer = row.get('layerId', 12)
            net = row.get('netName', '')
            if kind == 'LINE':
                ends = [xy(row[k+'X'], row[k+'Y']) for k in ('start', 'end')]
                yield 'trace', ident, net, layer, LineString(ends).buffer(row['width'] * MIL / 2)
            elif kind in ('VIA', 'PAD'):
                center = Point(xy(row['centerX'], row['centerY']))
                if kind == 'PAD':
                    pad = row['defaultPad']
                    if pad['padType'] != 'ELLIPSE' or pad['width'] != pad['height']:
                        raise ValueError('暂不支持非圆形独立焊盘')
                    yield 'hole', ident, net, layer, center.buffer(pad['width'] * MIL / 2)
                else:
                    yield 'via', ident, net, layer, center.buffer(row['viaDiameter'] * MIL / 2)
            elif kind in ('FILL', 'REGION'):
                for path in row['path']:
                    yield kind.lower(), ident, net, layer, outline(path)
            elif kind == 'ARC' or (kind == 'POLY' and layer in (1, 2)):
                raise ValueError('存在暂不支持的弧线或铜层折线')

    def impact(self, ref, candidate):
        obstacles = list(self.obstacles(ref))
        conflicts, lost, nets = [], [], set()
        edge = math.inf
        for old, new in zip(self.pads(self.parts[ref]), self.pads(candidate), strict=True):
            pin, net, layer, area = new
            if net:
                nets.add(net)
            edge = min(edge, area.distance(self.edge.boundary))
            if not self.edge.contains_properly(area):
                conflicts.append(dict(pin=pin, kind='outline'))
            for kind, source, other_net, side, obstacle in obstacles:
                if layer != 12 and side not in (12, layer):
                    continue
                touch = area.intersects(obstacle)
                if kind in ('trace', 'via', 'fill') and net and net == other_net:
                    if not touch and old[3].intersects(obstacle):
                        lost.append(dict(pin=pin, net=net, kind=kind, source=source))
                elif touch:
                    conflicts.append(dict(pin=pin, kind=kind, source=source, net=other_net))
        return dict(nets=sorted(nets), conflicts=conflicts, lostContacts=lost, edgeDistanceMm=round(edge, 6),
                    spacing=pcb_spacing.inspect(self,ref,candidate),
                    scope='已检查焊盘与封装平面轮廓。高度、插拔、丝印及铺铜需另核。')


def position_text(ref, part):
    return f"{ref}  ({part['xMm']:.4f}, {part['yMm']:.4f}) mm，{part['angle']:g}°"


def assess(source, plan, select):
    path = Path(source['path']).resolve()
    board = Layout(path)
    if source.get('pcbSha256', board.digest) != board.digest:
        raise ValueError('布局基线改变')
    ref = plan['ref']
    steps = []
    facts = dict(pcbSha256=board.digest)
    candidate = board.parts.get(ref)

    def call(name):
        nonlocal candidate
        if len(steps) >= len(plan['checks']) or name != plan['checks'][len(steps)]:
            raise ValueError('布局步骤超出范围、重复或缺少前置检查')
        if name == 'layout':
            data = board.inventory(ref)
            counts = dict(components=data['components'], selected=len(data['parts']))
            detail = f"布局  {data['components']} 个器件，板框范围 {data['boardBoundsMm']} mm"
            if ref:
                detail += '，' + position_text(ref, data['parts'][ref])
        elif name == 'move':
            candidate = at_position(candidate, plan['dx'], plan['dy'], plan['turn'])
            data = board.describe(candidate)
            counts = dict(moved=1, pads=len(data['pads']))
            detail = '预览  ' + position_text(ref, data)
        elif name == 'spacing':
            data = pcb_spacing.inspect(board,ref)
            counts = dict(checked=data['checked'],pairs=data['pairs'],missing=len(data['missing']))
            detail = pcb_spacing.describe(data)
        else:
            data = board.impact(ref, candidate)
            spacing = data['spacing']
            counts = dict(nets=len(data['nets']), conflicts=len(data['conflicts']), lost=len(data['lostContacts']),
                          pairs=spacing['pairs'],missing=len(spacing['missing']))
            detail = (f"影响  {', '.join(data['nets']) or '无网络'}，包络冲突 {counts['conflicts']} 处，"
                      f"可能脱离原铜线或过孔 {counts['lost']} 处。" + pcb_spacing.describe(spacing))
        facts[name] = data
        steps.append(dict(tool=name, result=counts, detail=detail))
        return counts

    if select:
        selection = select(plan, call)
    else:
        selection = None
        for name in plan['checks']:
            call(name)
    if len(steps) != len(plan['checks']) or sha256(path.read_bytes()).hexdigest() != board.digest:
        raise ValueError('未完成布局检查或 PCB 在检查期间改变')
    result = dict(status='reviewed', steps=steps, evidence=facts, selection=selection, answer='只读布局检查完成。')
    if 'spacing' in facts:
        result['answer'] = '仅核对二维封装轮廓，装配公差和插拔空间仍待复核。'
        if facts['spacing']['status']!='clear':
            result['status'] = 'blocked'
    if 'impact' in facts:
        impact = facts['impact']
        result['answer'] = impact['scope']
        if impact['conflicts'] or impact['lostContacts']:
            return dict(result, status='blocked', answer='需要调整位置或重新布线，未生成写入方案。')
        if impact['spacing']['status']!='clear':
            return dict(result,status='blocked',answer='封装净距不足或轮廓不完整，未生成写入方案。')
    if plan['edit']:
        from layout_edit import proposal
        try:
            change = proposal(path, board, ref, candidate)
        except (ValueError, KeyError, TypeError):
            return dict(result, status='blocked', answer='预检结束。写入需匹配的单板单页 .eprj3 目录工程。')
        return dict(result, status='awaiting_confirmation', plan=change,
                    answer=f'只在新副本移动 {ref}，保留现有走线。保存后重开复核。独立装配标记不会跟随，丝印与实物配合需复核。')
    return result
