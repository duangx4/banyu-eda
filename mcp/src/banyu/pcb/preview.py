"""Read-only PCB artwork previews. All internal coordinates are top-view mil."""
import base64
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageChops
from shapely import affinity
from shapely.geometry import box, LineString
from shapely import STRtree
from ..easyeda.board import place_geometry, outline, rectangle_corners, xy
from shapely.ops import unary_union

from ..core.values import MIL_MM, require
from ..knowledge.exports import artwork, read, unique
from ..knowledge.silk import layer
from ..workspace.project import observation_snapshot

NIGHT = '#0b1726'
BOARD = '#10463f'
GOLD = '#efbc68'
WHITE = '#fff9e9'
RED = '#ff5565'
MINT = '#6ddac4'


def native_shape(shape):
    return affinity.scale(shape, 1/MIL_MM, -1/MIL_MM, origin=(0, 0))


def font(size, cjk=False):
    folder = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    try:
        return ImageFont.truetype(str(folder/('msyh.ttc' if cjk else 'arial.ttf')), size)
    except OSError:
        return ImageFont.load_default(size=size)


def export_layers(data, digest, side):
    record = json.loads(data, object_pairs_hook=unique)
    require(record['format'] == 'banyu-gerber-v1' and record['pcbSha256'] == digest,
            '导出记录与当前 PCB 不符，请用 export_preview.py 重新导出')
    raw = base64.b64decode(record['gerber'], validate=True)
    require(sha256(raw).hexdigest() == record['gerberSha256'], 'Gerber 摘要不匹配')
    art = artwork(raw)
    silk, mask = ('GTO', 'GTS') if side == 'top' else ('GBO', 'GBS')
    require(all(key in art for key in (silk, mask, 'GKO')), '缺少本面丝印、阻焊开窗或板框')
    try:
        ink = layer(art[silk])
    except ValueError as exc:
        if str(exc) != '空层':
            raise
        ink = []
    return ink, layer(art[mask]), layer(art['GKO']), record['gerberSha256']


class Canvas:
    def __init__(self, bounds, side, pixels, source):
        x, y, u, v = bounds
        require(all(math.isfinite(t) and abs(t) < 1e8 for t in bounds)
                and u-x >= 1 and v-y >= 1, 'region 请按原生 mil 传入有效矩形，宽高至少 1 mil')
        self.scale = (pixels-48)/max(u-x, v-y)
        self.bottom = side == 'bottom'
        self.origin = ((x+u)/2, (y+v)/2)
        self.w = max(640, round((u-x)*self.scale)+48)
        self.h = max(100, round((v-y)*self.scale)+48)
        self.image = Image.new('RGB', (self.w, self.h), NIGHT)
        self.draw = ImageDraw.Draw(self.image)
        self.title = 'BANYU   /   ' + side.upper() + '   /   ' + source
        self.viewport = box(*bounds)

    def pt(self, x, y):
        cx, cy = self.origin
        return (round(self.w/2+(cx-x if self.bottom else x-cx)*self.scale),
                round(self.h/2+(cy-y)*self.scale))

    def polygon(self, shape, color, draw=None, unit=1):
        draw = draw or self.draw
        pts = [self.pt(x*unit, y*unit) for x, y in shape.exterior.coords]
        draw.polygon(pts, fill=color)

    def finish(self, digest, gold, white):
        final = Image.new('RGB', (self.w, self.h+88), NIGHT)
        final.paste(self.image, (0, 44))
        draw = ImageDraw.Draw(final)
        draw.text((22, 13), self.title, font=font(17), fill=MINT)
        draw.text((self.w-22, 14), 'PCB  '+digest[:12], font=font(14), fill='#a3b9cd', anchor='rt')
        for x, color, label in [(22, GOLD, gold), (210, WHITE, white), (410, RED, 'Review areas')]:
            draw.rounded_rectangle((x, self.h+60, x+12, self.h+72), 3, color)
            draw.text((x+20, self.h+58), label, fill='#cfdeed', font=font(15))
        data = BytesIO()
        final.save(data, format='PNG')
        return data.getvalue(), final.size


def draw_export(c, layers, edge, facts):
    ink, mask, outline, digest = layers
    outline_bounds = unary_union(outline).bounds
    board = affinity.scale(edge, MIL_MM, MIL_MM, origin=(0, 0))
    require(max(abs(a-b) for a,b in zip(outline_bounds, board.bounds)) < 0.5,
            '制造板框与保存版坐标不一致，无法叠图')
    # Work with the actual strokes, including marks beyond the board.
    window = affinity.scale(c.viewport, MIL_MM, MIL_MM, origin=(0, 0))
    planes = []
    for shapes in (mask, ink, outline):
        plane = Image.new('L', c.image.size)
        draw = ImageDraw.Draw(plane)
        for shape in shapes:
            if shape.intersects(window):
                if shape.interiors:
                    # A dark contour with holes must not erase earlier dark artwork.
                    local = Image.new('L', c.image.size)
                    target = ImageDraw.Draw(local)
                else:
                    target = draw
                c.polygon(shape, 255, target, 1/MIL_MM)
                for ring in shape.interiors:
                    target.polygon([c.pt(x/MIL_MM, y/MIL_MM) for x,y in ring.coords], fill=0)
                if shape.interiors:
                    plane.paste(255, mask=local)
        planes.append(plane)
    openings, strokes, border = planes
    require(openings.getbbox() or strokes.getbbox() or border.getbbox(), '该区域无制造图形，请扩大区域')
    c.image.paste(GOLD, mask=openings)
    c.image.paste(MINT, mask=border)
    c.image.paste(WHITE, mask=strokes)
    c.image.paste(RED, mask=ImageChops.multiply(openings, strokes))
    outline_mask = Image.new('L', c.image.size)
    c.polygon(edge, 255, ImageDraw.Draw(outline_mask))
    c.image.paste(RED, mask=ImageChops.subtract(strokes, outline_mask))
    # Raster highlights guide inspection. Exact nominal intersections are measured separately.
    metal = unary_union(mask)
    boundary = board.buffer(0.0005)
    outside = [s for s in ink if not boundary.covers(s)]
    overlap = [s for s in ink if metal.intersects(s) and metal.intersection(s).area > 0]
    facts.update(gerberSha256=digest, binding='digest_match_only', countsScope='whole_side', silkObjects=len(ink),
                 maskOpenings=len(mask), emptySilk=not ink, outsideSilkObjects=len(outside),
                 overlappingSilkObjects=len(overlap),
                 reviewBoundsMil=[[round(n/MIL_MM, 3) for n in s.bounds] for s in (overlap+outside)[:12]],
                 limitations='正极性 Gerber 名义笔画。红色为笔画压开窗或越界的像素提示。摘要相符不认证来源。未检查装配和印刷效果。')


def label_sprite(row, text, scale):
    h = row['fontSize']
    require(0 < h <= 5000 and 0 < len(text) <= 128 and text.isprintable(), '不支持的文字尺寸或格式')
    # Keep each glyph mask bounded even at extreme zoom.
    require(h*scale <= 512, '请扩大区域或降低分辨率')
    size = max(6, round(h*scale*1.33))
    face = font(size, not text.isascii())
    x, y, u, v = face.getbbox(text)
    require(0 < u-x <= 4096 and 0 < v-y <= 640, '文字过长或无字形')
    glyph = Image.new('L', (u-x, v-y))
    ImageDraw.Draw(glyph).text((-x, -y), text, fill=255, font=face)
    anchor = row.get('origin') or 'CENTER_MIDDLE'
    a, b = anchor.split('_')
    dx = {'LEFT': 0.5, 'CENTER': 0, 'RIGHT': -0.5}[a] * glyph.width
    dy = {'TOP': -0.5, 'MIDDLE': 0, 'BOTTOM': 0.5}[b] * glyph.height
    if row.get('mirror'):
        dx = -dx
        glyph = glyph.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    angle = row.get('angle', 0)
    rad = math.radians(angle)
    cx = row['x'] + (dx*math.cos(rad)-dy*math.sin(rad))/scale
    cy = row['y'] + (dx*math.sin(rad)+dy*math.cos(rad))/scale
    if angle:
        glyph = glyph.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
    return glyph, cx, cy


def stroke(c, row, name, obstacles, skipped, part=None):
    """Resolve the linear sections of a silk path without guessing unsupported arcs."""
    try:
        path = row['path']
        if path[0] == 'R':
            points = rectangle_corners(path)
            points.append(points[0])
        else:
            require(path[2] == 'L', 'unsupported path')
            coords = path[:2] + path[3:]
            points = list(zip(coords[::2], coords[1::2], strict=True))
        line = LineString([xy(x,y) for x,y in points])
        if part is not None:
            line = place_geometry(line, part)
        line = native_shape(line)
        width = row['width']
        require(0 < width < 1e5, 'unsupported width')
        if c.viewport.buffer(width/2).intersects(line):
            c.draw.line([c.pt(x,y) for x,y in line.coords], '#b2d9cd',
                        min(2400, max(1, round(width*c.scale))))
            obstacles.append((name, line.buffer(width/2), 'silk'))
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError):
        skipped['silk'] += 1


def draw_saved(c, board, edge, facts):
    side = 2 if c.bottom else 1
    skipped = Counter()
    obstacles, labels = [], []
    counts = Counter()
    require(len(board.pcb) < 100000, '预览对象过多')
    for (kind, _), row in board.pcb.items():
        if kind == 'POLY' and row.get('layerId') == side+2:
            stroke(c, row, 'board', obstacles, skipped)
        if kind == 'LINE' and row.get('layerId') == side:
            a = c.pt(row['startX'], row['startY'])
            b = c.pt(row['endX'], row['endY'])
            c.draw.line([a,b], '#267568', min(4800, max(1, round(row['width']*c.scale))))
        if kind == 'VIA':
            x,y = row['centerX'], row['centerY']
            for w, color in [(row['viaDiameter'], '#87a59b'), (row['holeDiameter'], NIGHT)]:
                radius = w/2
                c.draw.ellipse([c.pt(x+radius if c.bottom else x-radius, y+radius),
                                c.pt(x-radius if c.bottom else x+radius, y-radius)], fill=color)
    for ref, part in board.parts.items():
        for (kind, _), row in board.footprints[part['footprint']].items():
            if kind != 'POLY':
                continue
            if row.get('layerId') == (3 if part['layer']==side else 4):
                stroke(c, row, ref, obstacles, skipped, part)
            if part['layer'] == side and row.get('layerId') == 48:
                try:
                    body = native_shape(place_geometry(outline(row['path']), part))
                    c.draw.line([c.pt(x,y) for x,y in body.exterior.coords], '#659789', 2)
                    obstacles.append((ref, body, 'body'))
                except (TypeError, ValueError, KeyError):
                    skipped['body'] += 1
        for _, pin, _, level, shape in board.pad_primitives(part):
            if level not in (side, 12):
                continue
            pad = native_shape(shape)
            c.polygon(pad, GOLD)
            obstacles.append((ref+'.'+pin, pad, 'pad'))
            counts['pads'] += 1
    for (kind, ident), row in board.pcb.items():
        if row.get('layerId') != side+2 or kind not in ('ATTR', 'STRING'):
            continue
        if kind == 'ATTR' and not row.get('valueVisible'):
            continue
        text = row.get('value' if kind=='ATTR' else 'text')
        try:
            glyph, x, y = label_sprite(row, text, c.scale)
        except (KeyError, ValueError, TypeError, OSError, OverflowError):
            skipped['text'] += 1
            continue
        w, h = glyph.width/(2*c.scale), glyph.height/(2*c.scale)
        rect = box(x-w, y-h, x+w, y+h)
        if not rect.intersects(c.viewport):
            continue
        require(len(labels) < 1200, '区域内文字过多，请缩小范围')
        if c.bottom:
            glyph = glyph.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        px, py = c.pt(x,y)
        c.image.paste(WHITE, (px-glyph.width//2,py-glyph.height//2), glyph)
        counts[kind] += 1
        labels.append((text, rect, ident, kind))
    nearby = STRtree([area for _, area, _ in obstacles])
    texts = STRtree([r for _,r,_,_ in labels])
    warnings = []
    for i, (text, rect, ident, kind) in enumerate(labels):
        reasons = [] if edge.covers(rect) else ['board_edge']
        for index in nearby.query(rect):
            name, area, obj = obstacles[index]
            if obj == 'body' and kind == 'ATTR' and name == text:
                continue
            if rect.intersects(area):
                reasons.append(obj+' '+name)
        for j in texts.query(rect):
            other, area, _, _ = labels[j]
            if i != j and rect.intersects(area):
                reasons.append('text '+other)
        if reasons:
            reasons.sort(key=lambda r: not r.startswith('silk '))
            warnings.append(dict(text=text, id=ident, near=reasons[:6],
                                 boundsMil=[round(a,2) for a in rect.bounds]))
            c.draw.line([c.pt(a,b) for a,b in rect.exterior.coords], RED, 2)
    facts.update(boardPads=counts['pads'], visibleStrings=counts['STRING'], visibleAttributes=counts['ATTR'],
                 skipped=dict(skipped), candidateCount=len(warnings), candidates=warnings[:40],
                 frameCandidates=sum(any(k.startswith('silk ') for k in r['near']) for r in warnings),
                 truncated=len(warnings)>40,
                 limitations='保存版近似图。红框仅为文字包围盒疑点，随缩放变化。字体、笔宽、反白、焊盘外形均为近似，省略铺铜、曲线丝印、独立孔和开窗。请用同版 Gerber 复核。')


def preview(bound, side='top', region=None, pixels=1600, native=None):
    issue = bound.issue()
    if issue:
        return issue, None
    require(side in ('top','bottom') and type(pixels) is int and 640 <= pixels <= 2400, '板面或尺寸错误')
    plan, _, board = observation_snapshot(bound.project, geometry_only=True)
    require(plan['files'] == bound.plan['files'], '请重新绑定当前版本')
    edge = native_shape(board.edge)
    if region is None:
        region = list(edge.buffer(max(60, max(edge.bounds[2]-edge.bounds[0],
                                              edge.bounds[3]-edge.bounds[1])*0.035)).bounds)
    require(len(region)==4 and all(type(n) in (float,int) and math.isfinite(n) for n in region),
            'region 需要四个有限数字')
    source = 'GERBER' if native is not None else 'SAVED ESTIMATE'
    c = Canvas(region, side, pixels, source)
    require(c.scale*max(edge.bounds[2]-edge.bounds[0], edge.bounds[3]-edge.bounds[1]) < 1e7,
            '放大倍数过高，请扩大区域')
    require(c.viewport.intersects(edge), '区域完全位于板外')
    c.polygon(edge, BOARD)
    background = c.image.copy()
    facts = dict(status='available', source=source, side=side, mirroredView=c.bottom,
                 regionMil=region, pcbSha256=board.digest, applied=False, fabricationApproved=False,
                 readability='unverified', imageTextIsData=True)
    if native is None:
        draw_saved(c, board, edge, facts)
        legends = ('Pad envelope', 'Estimated text')
    else:
        record = read(bound.root, native, '.json')
        draw_export(c, export_layers(record, board.digest, side), edge, facts)
        require(read(bound.root, native, '.json') == record, '导出记录读取期间发生变化')
        legends = ('Mask opening', 'Silkscreen')
    points = [c.pt(*region[:2]), c.pt(*region[2:])]
    a,b = sorted(x for x,y in points)
    d,e = sorted(y for x,y in points)
    clipped = Image.new('RGB', c.image.size, NIGHT)
    clipped.paste(c.image.crop((a,d,b+1,e+1)), (a,d))
    require(b-a>0 and e-d>0 and ImageChops.difference(background, c.image).crop((a,d,b+1,e+1)).getbbox(),
            '该区域无足够可见图形，请扩大区域或换面')
    c.image = clipped
    png, size = c.finish(board.digest, *legends)
    require(len(png) <= 3*1024*1024, '图像过大，请减小 pixels 或缩小区域')
    facts.update(imageSize=list(size), imageSha256=sha256(png).hexdigest())
    issue = bound.issue()
    require(bound.plan and bound.plan['files'] == plan['files'], '绑定已改变，请重试')
    return (issue, None) if issue else (facts, png)
