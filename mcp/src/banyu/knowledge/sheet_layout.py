"""Structural checks on editable page objects. Coordinates use the schematic Y-up axis."""
from collections import defaultdict
import re

from shapely.geometry import Point, LineString, box
from shapely.ops import polygonize
from shapely import STRtree

from .checks import number

TITLE = re.compile(
    r'^\s*(?:第\s*)?(?P<number>[0-9]{1,3}|[一二三四五六七八九十百]+|[①-⑳])'
    r'(?:\s+|[区章节、:：）)]|[.．\-](?!\d)|(?<=[①-⑳]))'
    r'[^\r\n]*[\u3400-\u9fff]'
)


def point(row):
    x, y = row.get('x'), row.get('y')
    if number(x) and number(y) and row.get('yAxisDirection', 'up') == 'up':
        return Point(x, y)


def rectangle(row):
    if row.get('rotation', 0) or row.get('yAxisDirection', 'up') != 'up':
        return None
    if any(k in row for k in ('dotX1','dotY1','dotX2','dotY2')):
        coords = [row.get(k) for k in ('dotX1','dotY1','dotX2','dotY2')]
        if all(map(number, coords)) and coords[0] != coords[2] and coords[1] != coords[3]:
            return box(*coords)
        return None
    x = row.get('startX', row.get('x', row.get('x1')))
    y = row.get('startY', row.get('y', row.get('y1')))
    if not number(x) or not number(y):
        return None
    u, v = row.get('endX', row.get('x2')), row.get('endY', row.get('y2'))
    if not (number(u) and number(v)):
        w, h = row.get('width'), row.get('height')
        if not number(w) or not number(h):
            return None
        u, v = x+w, y-h
    if x != u and y != v:
        return box(x, y, u, v)


def frames(page):
    wires = {i for kind, i in page if kind == 'WIRE' and i}
    edges, boxes, unknown = [], [], set()
    for (kind, ident), row in page.items():
        if kind in ('RECT', 'RECTANGLE'):
            rect = rectangle(row)
            if rect is None:
                unknown.add(kind)
            else:
                boxes.append((ident, rect))
        elif kind == 'LINE' and row.get('lineGroup') not in wires:
            coords = [row.get(k) for k in ('startX', 'startY', 'endX', 'endY')]
            if all(map(number, coords)) and row.get('yAxisDirection', 'up') == 'up':
                edges.append(LineString([coords[:2], coords[2:]]))
            else:
                unknown.add(kind)
        elif kind not in ('LINE','WIRE','TEXT','ATTR','META','CANVAS','COMPONENT','ELE_PLACEHOLDER'):
            unknown.add(kind)
    for poly in polygonize(edges):
        if poly.equals(poly.envelope):
            boxes.append(('line-loop-'+str(len(boxes)+1), poly))
        else:
            unknown.add('non_rectangular_loop')
    return boxes, sorted(unknown)


def text_rect(row, text, pos):
    """Screen only. Font units, substitutions and actual glyph bounds need a rendered page."""
    size = row.get('fontSize')
    if not number(size) or size <= 0 or row.get('rotation', 0) or not text:
        return None
    align = str(row.get('align') or 'LEFT_MIDDLE').split('_')
    if len(align) != 2:
        return None
    dx = {'LEFT':0, 'CENTER':.5, 'RIGHT':1}.get(align[0])
    dy = {'BOTTOM':0, 'MIDDLE':.5, 'TOP':1}.get(align[1])
    if dx is None or dy is None:
        return None
    w = size*sum(.6 if ord(c)<128 else 1 for c in text)
    x, y = pos.x-w*dx, pos.y-size*dy
    return box(x, y, x+w, y+size)


def inspect_layout(page, sections, lines, required):
    attrs = defaultdict(dict)
    for (kind, _), row in page.items():
        if kind == 'ATTR':
            attrs[row.get('parentId')][row.get('key')] = row.get('value')
    frames_found, unsupported = frames(page)
    if len(frames_found)>512:
        raise ValueError('独立框过多，请分图页核对')
    frame_index = STRtree([rect for _,rect in frames_found])
    parts, sheets, tables, labels, titles = [], [], [], [], []
    problems, pending, suspects = [], [], []
    missing_shapes = 0
    for (kind, ident), row in page.items():
        if kind != 'COMPONENT':
            continue
        props = attrs[ident]
        symbol = sections.get(('SYMBOL', props.get('Symbol')), {})
        pos = point(row)
        if 'Page Size' in props or ('Border' in props and 'Title Block' in props):
            sheets.append(ident)
            if props.get('Border') in (0, False, '0'):
                problems.append('图纸外框已关闭')
            if props.get('Title Block') in (0, False, '0'):
                continue
            before = len(tables)
            if pos is not None and not row.get('rotation') and not row.get('isMirror'):
                for (typ, _), tab in symbol.items():
                    if typ != 'TABLE' or tab.get('rotation') or tab.get('yAxisDirection','up') != 'up':
                        continue
                    cols, rows = tab.get('colSizes'), tab.get('rowSizes')
                    if not (isinstance(cols,list) and isinstance(rows,list) and cols and rows
                            and all(number(x) and x>0 for x in cols+rows)
                            and number(tab.get('startX')) and number(tab.get('startY'))):
                        continue
                    x, y = pos.x+tab['startX'], pos.y+tab['startY']
                    tables.append(box(x, y-sum(rows), x+sum(cols), y))
            if len(tables)==before:
                pending.append('标题栏范围未解析')
            continue
        ref = props.get('Designator')
        if not ref:
            continue
        if pos is None:
            pending.append(str(ref)+' 坐标未解析')
            continue
        bounds = symbol.get(('PART', row.get('partId')), {}).get('BBOX')
        body = None
        if (isinstance(bounds,list) and len(bounds)==4 and all(map(number,bounds))
                and not row.get('rotation') and not row.get('isMirror')):
            a,b,c,d = bounds
            body = box(pos.x+a,pos.y+b,pos.x+c,pos.y+d)
        else:
            missing_shapes += 1
        parts.append((ident,str(ref),pos,body))
    if not sheets:
        pending.append('未识别图纸外框与标题栏，请核对图纸模板')
    if missing_shapes:
        pending.append(f'{missing_shapes} 个器件仅核对定位点')
    for (kind, ident), row in page.items():
        if kind == 'TEXT':
            text = row.get('value',row.get('text'))
        elif kind == 'ATTR' and row.get('valueVisible') and row.get('parentId') not in sheets:
            text = row.get('value')
        else:
            continue
        if not isinstance(text,str) or not text.strip():
            continue
        pos = point(row)
        if pos is None:
            if kind == 'TEXT':
                pending.append('存在无法定位的独立文字')
            continue
        if kind == 'TEXT' and TITLE.match(text):
            titles.append((ident,text[:100],pos))
        shape = text_rect(row,text,pos)
        if shape is not None:
            labels.append((ident,text[:80],shape,row.get('parentId'),row.get('key')))
        if any(tab.contains(pos) for tab in tables):
            problems.append('文字定位点进入标题栏 '+text[:48])
    if unsupported:
        pending.append('有未识别图形，需核对分框')
    if not parts:
        pending.append('缺少可定位的带位号器件')
    if required and parts:
        if not frames_found:
            problems.append('无独立功能框')
        if not titles:
            problems.append('无独立编号中文功能标题')
    for component_id, ref, pos, body in parts:
        if any(tab.contains(pos) for tab in tables):
            problems.append(ref+' 定位点进入标题栏')
        elif body is not None and any(tab.intersection(body).area>0 for tab in tables):
            suspects.append(ref+' 符号包围盒侵入标题栏')
    hits = sum(any(tab.intersection(line).length>0 for tab in tables) for line in lines)
    if hits:
        problems.append(f'{hits} 条导线进入标题栏')
    zones, owners, used, ids = [], defaultdict(list), set(), set()
    for ident, rect in frames_found:
        x, y, u, v = rect.bounds
        members = []
        for component_id, ref, pos, body in parts:
            if rect.contains(pos):
                members.append(ref)
                owners[component_id].append(ident)
                if body is not None and not rect.covers(body):
                    suspects.append(ref+' 符号可能跨框')
        headings = [(i,t) for i,t,p in titles if rect.contains(p) and p.x < (x+u)/2 and p.y > (y+v)/2]
        if any(tab.intersection(rect).area>0 for tab in tables):
            problems.append(f'框 {ident} 侵入标题栏')
        if required and members:
            if len(headings)!=1:
                problems.append(f'框 {ident} 左上区域需有一个编号中文标题')
            for i,t in headings:
                seq = TITLE.match(t)['number'].lstrip('0') or '0'
                if i in used or seq in ids:
                    problems.append('分区标题或编号重复 '+t)
                used.add(i)
                ids.add(seq)
        elif not members:
            pending.append(f'框 {ident} 无器件定位点，请确认是否为说明框')
        zones.append(dict(id=ident, bounds=list(rect.bounds), members=members[:80],
                          memberCount=len(members), titles=[t for i,t in headings[:4]]))
    if required and parts and frames_found and not any(z['memberCount'] and len(z['titles']) == 1 for z in zones):
        problems.append('未发现带器件且有编号标题的有效功能分区框')
    unassigned = [r for component_id,r,_,_ in parts if not owners[component_id]]
    multiple = [r for component_id,r,_,_ in parts if len(owners[component_id])>1]
    if required and frames_found and unassigned:
        problems.append('器件未归入功能框 '+', '.join(unassigned[:12]))
    if required and multiple:
        problems.append('器件重复归框 '+', '.join(multiple[:12]))
    active = [r for (_,r),zone in zip(frames_found,zones) if zone['memberCount']]
    if required and len(active)==1 and len(parts)>1:
        if len(titles)==1 and not any(t in active[0].bounds for _,t,_ in titles):
            problems.append('单个非空框无编号标题，不能作为已完成的功能分区')
        else:
            pending.append('只识别到一个非空框，需按电路功能确认是否已分区')
    if required and len(titles)>len(used) and frames_found:
        pending.append('有编号中文标题未落入对应的非空框左上区域')
    index = STRtree(active)
    for i,r in enumerate(active):
        if any(j<i and r.intersection(active[j]).area>0 for j in index.query(r)):
            problems.append('非空功能框互相重叠')
            break
    index = STRtree([item[2] for item in labels])
    wire_index = STRtree(lines)
    bodies = [(ref,b) for _,ref,_,b in parts if b is not None]
    body_index = STRtree([b for _,b in bodies])
    checks = defaultdict(list)
    def note(code, desc):
        if len(checks[code])<12:
            checks[code].append(desc)
    for i,(_,text,r,parent,role) in enumerate(labels):
        if any(tab.intersection(r).area>0 for tab in tables):
            note('titleBlock', text+' 文字范围可能侵入标题栏')
        for j in index.query(r):
            if j<i and r.intersection(labels[j][2]).area>0:
                note('text',text+' 与 '+labels[j][1]+' 文字范围可能重叠')
                break
        for j in frame_index.query(r):
            if r.intersection(frames_found[j][1].boundary).length>0:
                note('frame', text+' 文字可能压功能框线')
                break
        for j in wire_index.query(r):
            # A net label commonly starts on its own wire. Skip it here.
            if role=='NET':
                break
            if r.intersection(lines[j]).length>0:
                note('wire', text+' 文字可能压导线')
                break
        for j in body_index.query(r):
            ref,body = bodies[j]
            if body.intersection(r).area>0:
                note('symbol', text+' 文字可能压符号 '+ref)
                break
    for items in checks.values():
        suspects.extend(items)
    functional = sum(z['memberCount'] > 0 and len(z['titles']) == 1 for z in zones)
    return dict(required=required, sheetFrames=len(sheets), titleBlocks=[list(b.bounds) for b in tables],
                titleBlockWireHits=hits, frameCount=len(zones), functionalFrameCount=functional,
                numberedChineseTitles=len(titles),
                designators=len(parts), zones=zones[:48], unassigned=unassigned[:80], multiple=multiple[:80],
                issues=problems[:40], pending=pending[:20], unsupported=unsupported[:20],
                visualCandidates=suspects[:30], textReview=dict(checks),
                estimatedTextBoxes=len(labels), layoutReady=False if problems else None,
                method='原理图坐标，右上为正。仅检查独立矩形、闭合矩形线框和独立标题定位点。文字范围为估算。'
                       '复杂图形、功能归属、笔画避让和线宽需核对同版整页及局部图。')
