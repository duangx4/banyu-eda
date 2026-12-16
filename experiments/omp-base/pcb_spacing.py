'''Top-side mechanical screening from the native package outlines, in board mm.'''
from itertools import combinations
from pathlib import Path
import math
import tomllib

LIBRARY = Path(__file__).resolve().parents[2]/'tools/boardkit/library.toml'
with LIBRARY.open('rb') as stream:
    POLICY = tomllib.load(stream)['spacing']


class SpacingError(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__(describe(report))


def body(master, part):
    from shapely import affinity
    from shapely.ops import unary_union
    from pcb_layout import outline
    shapes = []
    for (kind,_),row in master.items():
        if row.get('layerId') != 48:
            continue
        if kind not in ('POLY','FILL') or not row.get('path'):
            raise ValueError('封装外形不是闭合直线轮廓')
        paths = row['path'] if kind=='FILL' else [row['path']]
        shapes.extend(outline(path) for path in paths)
    if not shapes:
        raise ValueError('缺少封装外形')
    # Library origins may be on a pin row, far from the centre of the housing.
    shape = affinity.rotate(unary_union(shapes),-part['angle'],origin=(0,0))
    return affinity.translate(shape,part['xMm'],part['yMm'])


def inspect(board, ref=None, candidate=None, *, limits=None):
    from shapely.ops import unary_union
    if ref is not None and ref not in board.parts:
        raise ValueError('找不到器件 '+ref)
    if candidate is not None and ref is None:
        raise ValueError('预览位置缺少位号')
    limits = {} if limits is None else limits
    if not isinstance(limits,dict) or any(type(n) not in (float,int) or not math.isfinite(n) or n<=0 for n in limits.values()):
        raise ValueError('封装间距必须是正数')
    bodies,pads,targets,missing = {},{},{},[]
    seen = set()
    for key in sorted(board.parts):
        part = candidate if key==ref and candidate is not None else board.parts[key]
        master = board.footprints[part['footprint']]
        title = master['META','META']['title']
        seen.add(title)
        targets[key] = max(POLICY['footprints'].get(title,POLICY['body']),limits.get(title,0))
        pads[key] = unary_union([area for _,_,_,area in board.pads(part)])
        if pads[key].is_empty:
            raise ValueError('器件缺少焊盘 '+key)
        try:
            bodies[key] = body(master,part)
        except (ValueError,TypeError,IndexError):
            missing.append(key)
    if limits.keys()-seen:
        raise ValueError('间距规则未匹配封装')

    violations,closest,neighbors = [],{},{}
    limiting = None
    def record(kind,a,b,gap,goal):
        nonlocal limiting
        row = dict(kind=kind,a=a,b=b,mm=round(gap,6),limitMm=goal)
        if kind not in closest or row['mm'] < closest[kind]['mm']:
            closest[kind] = row
        if kind=='body':
            for key,other in ((a,b),(b,a)):
                if key not in neighbors or row['mm']<neighbors[key]['mm']:
                    neighbors[key] = dict(ref=other,mm=row['mm'],limitMm=goal)
        if limiting is None or row['mm']-goal < limiting['mm']-limiting['limitMm']:
            limiting = row
        if gap+1e-8 < goal:
            violations.append(row)

    for a,shape in bodies.items():
        if ref is None or a==ref:
            gap = shape.distance(board.edge.boundary) if board.edge.contains_properly(shape) else 0.
            record('edge',a,None,gap,POLICY['edge'])
    for a,b in combinations(pads,2):
        if ref is not None and ref not in (a,b):
            continue
        if a in bodies and b in bodies:
            record('body',a,b,bodies[a].distance(bodies[b]),max(targets[a],targets[b]))
        for src,dst in ((a,b),(b,a)):
            if src in bodies:
                record('pad',src,dst,bodies[src].distance(pads[dst]),POLICY['pad'])
    pairs = {tuple(sorted((v['a'],v['b'] or ''))) for v in violations}
    return dict(status='blocked' if violations else 'incomplete' if missing else 'clear',
                checked=len(bodies),total=len(pads),missing=missing,closest=closest,limiting=limiting,
                pairs=len(pairs),violations=violations,neighbors=neighbors)


def describe(report):
    text = f"封装间距  轮廓 {report['checked']}/{report['total']}，需复核 {report['pairs']} 组"
    if report['missing']:
        text += '，缺少可用轮廓 '+', '.join(report['missing'][:6])
    hit = report['limiting']
    if hit:
        target = hit['b'] or '板边'
        if hit['kind']=='pad':
            target += ' 焊盘'
        text += f"，最紧约束 {hit['a']} 至 {target} {hit['mm']:.3f} mm，目标 {hit['limitMm']:g} mm"
    return text
