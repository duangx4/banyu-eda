"""Screen saved two-sided pad geometry, footprint strokes and track endpoints."""
from collections import Counter, defaultdict
from math import degrees, hypot, isfinite, radians, sin, cos, tan, atan2, pi, ceil, sqrt

from shapely import LineString, Point, STRtree, affinity, box

from ..core.values import MIL_MM, require
from ..easyeda.board import xy, place_geometry, outline


def _corners(board, coverage):
    ends = defaultdict(list)
    terminals = defaultdict(list)
    stats = coverage['corners'] = dict(inPad=0, inVia=0, unknown=0, outside=0, branches=0)
    for part in board.parts.values():
        for ident, _, net, layer, area in board.pad_primitives(part):
            pad = board.footprints[part['footprint']]['PAD', ident]
            nominal = _nominal(pad, part, area)
            for side in ((1, 2) if layer == 12 else (layer,)):
                terminals[net, side].append(('inPad' if nominal is not None else 'unknown',
                                             nominal if nominal is not None else area))
    for (kind, identifier), row in board.pcb.items():
        if kind == 'VIA' and row.get('viaType') == 'NORMAL' and row.get('viaDiameter'):
            area = Point(xy(row['centerX'], row['centerY'])).buffer(row['viaDiameter'] * MIL_MM / 2, 64)
            for side in (1, 2):
                terminals[row['netName'], side].append(('inVia', area))
        if kind != 'LINE' or row['layerId'] not in (1, 2):
            continue
        start = row['startX'], row['startY']
        end = row['endX'], row['endY']
        for point, other in ((start, end), (end, start)):
            key = row['netName'], row['layerId'], point
            ends[key].append((identifier, other[0] - point[0], other[1] - point[1]))
    trees = {key: STRtree([area for _, area in items]) for key, items in terminals.items()}
    # Near endpoints are a separate observation, never an edge in the routing graph.
    buckets = defaultdict(list)
    for (net, layer, point), edges in ends.items():
        buckets[net, layer, tuple(round(v * MIL_MM, 3) for v in point)].append((point, edges))
    near = coverage['nearCorners'] = dict(gridMm=.001, count=0, sameTerminal=0, examples=[])
    for (net, layer, _), entries in buckets.items():
        if len(entries) != 2 or any(len(edges) != 1 for _, edges in entries):
            continue
        (p, [(a, dx, dy)]), (q, [(b, ex, ey)]) = entries
        angle = degrees(atan2(abs(dx * ey - dy * ex), dx * ex + dy * ey))
        if a == b or angle > 95 or not min(hypot(dx, dy), hypot(ex, ey)):
            continue
        near['count'] += 1
        key = net, layer
        tree = trees.get(key)
        common = set()
        if tree is not None:
            common = set(tree.query(Point(xy(*p)), predicate='covered_by'))
            common.intersection_update(tree.query(Point(xy(*q)), predicate='covered_by'))
        same = any(terminals[key][i][0] != 'unknown' for i in common)
        near['sameTerminal'] += int(same)
        if len(near['examples']) < 8:
            near['examples'].append(dict(net=net, layer=layer, traceIds=[a,b], angleDeg=round(angle,5),
                                         gapMil=hypot(p[0]-q[0],p[1]-q[1]), sameTerminal=same))
    for (net, layer, point), incident in ends.items():
        if len(incident) != 2:
            stats['branches'] += int(len(incident) > 2)
            continue
        (first, dx, dy), (second, ex, ey) = incident
        if min(hypot(dx,dy),hypot(ex,ey)) <= 0:
            continue
        angle = degrees(atan2(abs(dx * ey - dy * ex), dx * ex + dy * ey))
        if angle > 95 + 1e-9:
            continue
        key = net, layer
        tree = trees.get(key)
        labels = set()
        if tree is not None:
            labels = {terminals[key][i][0] for i in tree.query(Point(xy(*point)), predicate='covered_by')}
        location = next((label for label in ('inPad','inVia','unknown') if label in labels), 'outside')
        stats[location] += 1
        if location in ('inPad', 'inVia'):
            continue
        code = 'right_angle' if abs(angle - 90) < 1e-8 else 'tight_bend'
        yield dict(code=code, level='unknown' if location == 'unknown' else 'style', net=net, layer=layer,
                   angleDeg=round(angle, 5), terminal=location, atMil=list(point), traceIds=[first, second])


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
    return place_geometry(LineString(points), part).buffer(width * MIL_MM / 2)


def _nominal(raw, part, area):
    shape = raw['defaultPad']
    kind = shape['padType']
    if kind == 'POLYGON' or (kind == 'RECT' and shape.get('radius',0)==0):
        return area
    w, h = shape['width'] * MIL_MM / 2, shape['height'] * MIL_MM / 2
    if kind == 'ELLIPSE' and w == h:
        return area.centroid.buffer(w, 64)
    if kind not in ('RECT', 'OVAL'):
        return None
    percent = 100 if kind == 'OVAL' else shape['radius']
    if type(percent) not in (int,float) or not 0 < percent <= 100:
        return None
    radius = min(w,h) * (percent / 100)
    a,b = w-radius,h-radius
    core = (box(-a,-b,a,b) if min(a,b)>0 else
            LineString([(-a,-b),(a,b)]) if max(a,b)>0 else Point(0,0))
    angle = part['angle'] + (-1 if part['layer']==2 else 1)*raw['padAngle']
    center = area.centroid
    return affinity.translate(affinity.rotate(core,-angle,origin=(0,0)),center.x,center.y).buffer(radius,64)


def _line_ends(master):
    ends = defaultdict(list)
    for (kind,_),row in master.items():
        path = row.get('path') or []
        if kind!='POLY' or row.get('layerId') not in (3,4) or len(path)<5 or path[2]!='L':
            continue
        values = path[:2]+path[3:]
        if len(values)%2 or not all(type(v) in (int,float) and isfinite(v) for v in values):
            continue
        for x,y,u,v in (values[:4],values[-2:]+values[-4:-2]):
            ends[row['layerId'],x,y].append((u-x,v-y))
    return ends


def _arc_hint(row, ends):
    # Compare outward tangents in saved local coordinates before side reflection.
    x,y,_,deg,u,v = row['path']
    chord = atan2(v-y,u-x)
    votes = set()
    for anchor,side in (((x,y),-1),((u,v),1)):
        lines = ends.get((row['layerId'],*anchor),())
        if len(lines)!=1:
            continue
        dx,dy = lines[0]
        if not hypot(dx,dy):
            continue
        direction = atan2(dy,dx)
        matches = [sign for sign in (1,-1) if side*cos(direction-chord-side*sign*radians(deg)/2)>=cos(radians(1))]
        if len(matches)==1:
            votes.add(matches[0])
    if len(votes)>1:
        return 'conflict'
    return 'asSaved' if 1 in votes else 'reversed' if votes else 'unknown'


def _curves(row, part):
    path = row.get('path') or []
    width = row.get('width')
    circle = len(path)==4 and path[0]=='CIRCLE'
    if not circle and not (len(path)==6 and path[2]=='ARC'):
        return ()
    values = path[1:] if circle else path[:2]+path[3:]
    if not all(type(v) in (int,float) and isfinite(v) and abs(v)<1e8 for v in [width,*values]) or width<=0:
        return ()
    if circle:
        x,y,r = values
        if r<=0:
            return ()
        specs = [(x,y,0,2*pi)]
    else:
        x,y,deg,u,v = values
        if not 0<abs(deg)<360 or (x,y)==(u,v):
            return ()
        dx,dy = u-x,v-y
        sweep = radians(deg)
        if not sin(sweep/2):
            return ()
        r = hypot(dx,dy)/(2*abs(sin(sweep/2)))
        if not isfinite(r) or r>1e8:
            return ()
        # The saved sweep sign has not been calibrated against a native render.
        specs = []
        for turn in (sweep,-sweep):
            k = .5/tan(turn/2)
            cx,cy = (x+u)/2-dy*k,(y+v)/2+dx*k
            specs.append((cx,cy,atan2(y-cy,x-cx),turn))
    # Bound chord sagitta in mil and reject work outside the segment budget.
    tolerance = min(.001,width/100)
    if tolerance<1e-10:
        return ()
    count = max(16,ceil(abs(specs[0][3])*sqrt(r/(8*tolerance))))
    if count>4096:
        return ()
    strokes = []
    for cx,cy,start,turn in specs:
        angles = (start+turn*i/count for i in range(count+1))
        points = [xy(cx+r*cos(t),cy+r*sin(t)) for t in angles]
        if circle:
            points[-1] = points[0]
        else:
            points[0],points[-1] = xy(x,y),xy(u,v)
        strokes.append(place_geometry(LineString(points),part).buffer(width*MIL_MM/2))
    return strokes


def _fill(row, part):
    paths = row.get('path')
    width = row.get('width')
    if (row.get('fillStyle') != 'SOLID' or not isinstance(paths,list) or len(paths)!=1
            or type(width) not in (float,int) or not isfinite(width) or not 0<=width<1e8):
        return ()
    path = paths[0]
    if not isinstance(path,list) or not path or len(path)>8193:
        return ()
    coords = path[1:] if path[0]=='R' else path[:2]+path[3:]
    if any(type(v) not in (int,float) or not isfinite(v) or abs(v)>=1e8 for v in coords):
        return ()
    try:
        area = place_geometry(outline(path),part)
    except ValueError:
        return ()
    # Keep a possible border separate from the solid interior.
    return (area,area.buffer(width*MIL_MM/2)) if width else (area,)


def _visibility(row):
    flags = row.get('keyVisible'), row.get('valueVisible')
    if all(flag is False for flag in flags):
        return 'hidden'
    return 'visible' if any(flag is True for flag in flags) else 'unknown'


def _pad_index(board, coverage):
    pads, areas = [], []
    for ref, part in board.parts.items():
        master = board.footprints[part['footprint']]
        for identifier, number, net, layer, area in board.pad_primitives(part):
            if layer == 12:
                coverage['skippedThroughPads'] += 1
                continue
            require(layer in (1,2), '未知贴片层')
            raw = master['PAD', identifier]
            area = _nominal(raw,part,area)
            if area is None:
                coverage['skippedPadShapes'] += 1
                continue
            pads.append(dict(ref=ref, pin=number, padId=identifier, net=net, layer=layer))
            areas.append(area)
    coverage['checkedSmdPads'] = len(pads)
    coverage['smdBySide'] = {side:sum(p['layer']==layer for p in pads) for side,layer in (('top',1),('bottom',2))}
    return pads, STRtree(areas)


def _text_anchors(board, pads, index, coverage):
    # Board attributes already use absolute coordinates, including bottom labels.
    stats = coverage['boardTextAnchors']
    for (kind, identifier), row in board.pcb.items():
        if kind not in ('ATTR','STRING') or row.get('layerId') not in (3,4):
            continue
        if kind=='ATTR' and _visibility(row)!='visible':
            continue
        if kind=='STRING' and (not isinstance(row.get('text'),str) or not row['text'].strip()):
            stats['skipped'] += 1
            continue
        x,y = row.get('x'),row.get('y')
        if not all(type(v) in (int,float) and isfinite(v) and abs(v)<1e8 for v in (x,y)):
            stats['skipped'] += 1
            continue
        layer = row['layerId']-2
        stats['top' if layer==1 else 'bottom'] += 1
        point = Point(xy(x,y))
        for pos in sorted(index.query(point)):
            if pads[pos]['layer']==layer and index.geometries[pos].covers(point):
                yield dict(code='board_text_anchor_on_smd',level='unknown',pad=pads[pos],
                           textId=identifier,textKind=kind,layer=layer,atMil=[x,y],
                           glyphOverlap='unverified')


def _glyph_hits(board, pads, index, coverage):
    from PIL import ImageChops
    from ..pcb.preview import label_sprite
    from shapely import contains_xy
    import numpy as np

    scale = 2
    stats = coverage['glyphMasks']
    labels = []
    pixels = 0
    for (kind, ident), row in board.pcb.items():
        if kind not in ('ATTR','STRING') or row.get('layerId') not in (3,4):
            continue
        if kind=='ATTR' and _visibility(row)=='hidden':
            continue
        text = row.get('value' if kind=='ATTR' else 'text')
        if (kind=='ATTR' and (row.get('valueVisible') is not True or row.get('keyVisible') is not False)
                or not isinstance(text,str) or not text.strip() or not text.isascii()
                or not all(type(v) in (int,float) and isfinite(v) and abs(v)<1e8
                           for v in (row.get('x'),row.get('y'),row.get('fontSize'),row.get('angle',0)))):
            stats['skipped'] += 1
            continue
        if pixels >= 8000000 or len(labels)>=1200:
            stats['skipped'] += 1
            continue
        try:
            mask,x,y = label_sprite(row,text,scale)
        except (ValueError,KeyError,TypeError,OSError,OverflowError,AttributeError):
            stats['skipped'] += 1
            continue
        mask = mask.point(lambda v: 255 if v>=128 else 0)
        if not mask.getbbox():
            stats['skipped'] += 1
            continue
        pixels += mask.width*mask.height
        left,top = round(x*scale-mask.width/2),round(-y*scale-mask.height/2)
        rect = box(left,top,left+mask.width,top+mask.height)
        labels.append((rect,mask,row['layerId']-2,ident,text))
    stats['checked'] = len(labels)
    tree = STRtree([item[0] for item in labels])
    budget = 32000000
    for i,(rect,mask,side,ident,text) in enumerate(labels):
        left,top,right,bottom = map(int,rect.bounds)
        common = dict(level='unknown',layer=side,textId=ident,text=text,basis='approximate_glyph_mask')
        for j in sorted(tree.query(rect)):
            other,ink,face,key,value = labels[j]
            if j<=i or side!=face:
                continue
            a,b,c,d = map(int,other.bounds)
            x,y,u,v = max(left,a),max(top,b),min(right,c),min(bottom,d)
            if x>=u or y>=v:
                continue
            budget -= (u-x)*(v-y)
            if budget<0:
                stats['truncated']=True
                return
            overlap = ImageChops.multiply(mask.crop((x-left,y-top,u-left,v-top)),
                                          ink.crop((x-a,y-b,u-a,v-b)))
            if overlap.getbbox():
                yield dict(common,code='text_on_text_candidate',otherTextId=key,otherText=value,
                           overlapPixels=overlap.histogram()[255])
        unit = MIL_MM/scale
        for j in sorted(index.query(box(left*unit,top*unit,right*unit,bottom*unit))):
            if pads[j]['layer']!=side:
                continue
            budget -= mask.width*mask.height
            if budget<0:
                stats['truncated']=True
                return
            yy,xx = np.nonzero(np.asarray(mask))
            count = int(contains_xy(index.geometries[j],(left+xx+.5)*unit,(top+yy+.5)*unit).sum())
            if count:
                yield dict(common,code='text_on_smd_candidate',pad=pads[j],overlapPixels=count)


def _overlaps(board, coverage):
    pads, index = _pad_index(board, coverage)
    for (kind, identifier), row in board.pcb.items():
        if kind != 'VIA':
            continue
        if row.get('viaType') != 'NORMAL':
            coverage['skippedVias'] += 1
            continue
        require(type(row.get('holeDiameter')) in (float,int) and isfinite(row['holeDiameter'])
                and row['holeDiameter']>0, '无效的过孔钻径')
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
        ends = _line_ends(board.footprints[part['footprint']])
        for (kind, identifier), row in board.footprints[part['footprint']].items():
            if row.get('layerId') not in (3,4):
                continue
            layer = part['layer'] if row['layerId']==3 else 3-part['layer']
            if kind == 'ATTR' and _visibility(row)=='hidden':
                coverage['hiddenFootprintAttrs'] += 1
                continue
            stroke = _stroke(row, part) if kind == 'POLY' else None
            strokes = [stroke] if stroke is not None else _curves(row,part) if kind=='POLY' else ()
            if kind == 'FILL':
                strokes = _fill(row,part)
            if not strokes:
                coverage['skippedSilkPrimitives'] += 1
                path = row.get('path') or []
                reason = kind if kind in ('ATTR','STRING','FILL') else 'other'
                if kind=='POLY':
                    reason = 'arc' if 'ARC' in path else 'circle' if 'CIRCLE' in path else 'otherPolyline'
                skipped = coverage['skippedSilkByType']
                skipped[reason] = skipped.get(reason,0)+1
                continue
            metric = 'checkedSilkPolylines' if stroke is not None else 'checkedSilkCircles' if len(strokes)==1 else 'screenedSilkArcs'
            coverage['screenedSilkFills' if kind=='FILL' else metric] += 1
            hint = None
            if kind=='POLY' and len(strokes)==2:
                hint = _arc_hint(row,ends)
                coverage['arcTangentHints'][hint] += 1
            for pos in sorted({pos for candidate in strokes for pos in index.query(candidate)}):
                pad = pads[pos]
                if pad['layer'] != layer:
                    continue
                overlaps = [candidate.intersection(index.geometries[pos]) for candidate in strokes]
                found = [area for area in overlaps if area.area>1e-10]
                if found:
                    uncertain = len(found)!=len(strokes)
                    code = 'silk_arc_direction_unknown' if uncertain else 'footprint_silk_on_smd'
                    if not uncertain and pad['ref']==ref:
                        code = 'own_silk_on_smd'
                    if uncertain and kind=='FILL':
                        code = 'silk_fill_border_unknown'
                    point = found[0].representative_point()
                    hit = hits.setdefault((pos,code), dict(code=code, level='unknown' if uncertain else 'process_review',
                                          silkRef=ref, silkIds=[], pad=pad,
                                          atMil=[round(point.x / MIL_MM, 4), round(-point.y / MIL_MM, 4)]))
                    hit['silkIds'].append(identifier)
                    if hint is not None:
                        hit.setdefault('arcHints',{})[identifier] = hint
        yield from hits.values()
    yield from _text_anchors(board,pads,index,coverage)
    yield from _glyph_hits(board,pads,index,coverage)


def screen(board, offset=0, limit=25, *, sheet_checked=False, observe=None):
    require(offset >= 0 and 1 <= limit <= 100, 'offset 应非负，limit 为 1 至 100')
    coverage = dict(checkedVias=0, checkedSilkPolylines=0, skippedSilkPrimitives=0,
                    hiddenFootprintAttrs=0, screenedSilkFills=0,
                    boardSilkAttrs=dict(hidden=0,visible=0,unknown=0),
                    boardTextAnchors=dict(top=0,bottom=0,skipped=0),
                    glyphMasks=dict(checked=0,skipped=0,truncated=False,pixelsPerMil=2),
                    arcTangentHints=dict(asSaved=0,reversed=0,conflict=0,unknown=0),
                    checkedSilkCircles=0, screenedSilkArcs=0,
                    skippedThroughPads=0, skippedPadShapes=0, skippedVias=0, skippedSilkByType={})
    for (kind,_),row in board.pcb.items():
        if kind=='ATTR' and row.get('layerId') in (3,4):
            coverage['boardSilkAttrs'][_visibility(row)] += 1
    findings, counts = [], Counter()
    total = 0
    for check in (_overlaps(board, coverage), _corners(board, coverage)):
        for row in check:
            counts[row['code']] += 1
            if observe is not None:
                observe(row)
            if offset <= total < offset + limit:
                findings.append(row)
            total += 1
    return dict(scope='saved_geometry_only', units='native_epcb2_mil', coverage=coverage,
                total=total, counts=dict(counts), offset=offset, findings=findings,
                nextOffset=offset + limit if offset + limit < total else None,
                action='review_findings' if total else 'review_unchecked_items',
                advice={'via_drill_on_smd': '核对钢网、填孔盖铜工艺，优先把钻孔移出贴片焊盘。',
                        'text_on_text_candidate':'同面替代字形笔画相交，核对原生位号并调整文字位置或朝向。',
                        'text_on_smd_candidate':'替代字形笔画进入同面标称贴片焊盘，核对原生丝印与阻焊开窗。',
                        'own_silk_on_smd': '封装自身丝印与标称焊盘重叠，请核对封装图元和实际开窗。',
                        'board_text_anchor_on_smd': '文字锚点落在同面贴片铜形内或边界上。请核对同版丝印笔画和开窗，锚点不代表压盘。',
                        'silk_fill_border_unknown': '仅假设填充外扩半线宽时相交，请查同版原生丝印。',
                        'silk_arc_direction_unknown': '仅一个假设弧向相交，坐标仅为候选，请查同版原生丝印。',
                        'footprint_silk_on_smd': '拉开器件或调整轮廓，复核对应面的丝印与阻焊开窗。',
                        'tight_bend': '核对小夹角和扇出；95 度是筛查界线，不是电气规则。',
                        'right_angle': '按布线偏好检查独立直角，可改为 45° 倒角；不是电气判错。'},
                method='双面贴片标称铜形与普通通孔过孔钻孔、自身及其他封装同面丝印直线、圆环和单弧求交。圆环末项按半径，弧按正负两种扫角筛查，单向命中标为未知。曲线按折线近似。'
                       '单闭合实心填充与可能边宽分别筛查。除锚点外，用替代字体按每 mil 两像素估算板级 ASCII 文字互叠和压盘，非原生笔画，未命中不排除冲突。'
                       'arcTangentHints 仅统计局部同层唯一相接直线在 1 度内支持的扫角符号，不决定实际弧向。'
                       '同层同网恰有两条直线端点精确重合、夹角不大于95度；同网标称盘孔内汇接单计。未合并邻点、不推断线中接点。',
                unchecked=['位号与文字笔画、复杂曲线及板级丝印；单弧双向筛查，原生弧向未校准', '阻焊与钢网、焊盘偏移修正、填孔工艺',
                           *([] if sheet_checked else ['原理图图面']), '参数依据、极性、装配外壳', '连通性、原生 ERC/DRC、实物'],
                applied=False, fabricationApproved=False)
