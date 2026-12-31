"""EasyEDA positive two-layer exports. All internal coordinates are mm, Y down."""
from collections import Counter
import re
import warnings

from gerbonara import GerberFile
from gerbonara.utils import MM
import shapely as sh
from shapely import affinity
from shapely.geometry import Point, LineString

from ..core.values import require, MIL_MM
from ..easyeda.board import xy
from .checks import HRO, UNKNOWN, PASS, FAIL, result
from .silk import contour


def gerber(raw):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        return GerberFile.from_string(raw.decode("utf-8-sig"))


def _recover_region(shape):
    # Native keyhole pours can double back. Never choose between different fills.
    require(sh.is_valid_reason(shape).startswith(("Ring Self-intersection", "Self-intersection")),
            "不支持的铜区几何")
    fixed, alternative = shape.buffer(0), sh.make_valid(shape)
    require(fixed.is_valid and alternative.is_valid and fixed.area > 0
            and abs(shape.area-fixed.area) < 1e-8 and abs(fixed.area-alternative.area) < 1e-8
            and fixed.symmetric_difference(alternative).area < 1e-8, "铜区自交无法唯一恢复")
    return fixed


def copper(raw):
    areas, repaired = [], 0
    for obj in gerber(raw).objects:
        pieces = list(obj.to_primitives(unit=MM))
        require(obj.polarity_dark and pieces, "仅处理正极性铜层")
        for piece in pieces:
            require(piece.polarity_dark, "不支持负极性铜层")
            s = contour(piece)
            if not s.is_valid:
                s = _recover_region(s)
                repaired += 1
            require(s.is_valid and s.area > 0, "无效铜区")
            areas.append(s)
    require(areas, "空铜层")
    return list(sh.get_parts(affinity.scale(sh.union_all(areas), 1, -1, origin=(0, 0)))), repaired


def drill_paths(raw, plated):
    """Limited metric absolute Excellon dialect, no implicit decimal coordinates."""
    header, body = raw.decode("ascii").replace("\r", "").split("\nG90\n")
    units = [line for line in header.splitlines() if line.startswith(("METRIC", "INCH"))]
    require(units in (["METRIC,LZ,0000.00000"], ["METRIC,LZ,0000.000000"])
            and (";TYPE=PLATED" if plated else ";TYPE=NON_PLATED") in header.splitlines(),
            "钻孔文件单位或孔型不符")
    definitions = re.findall(r"^(T\d+)C(\d+\.\d+)$", header, re.M)
    tools = dict(definitions)
    require(len(tools) == len(definitions) == sum(s.startswith('T') for s in header.splitlines()),
            '重复或不支持的钻刀定义')
    tool, points = None, []
    lines = body.strip().splitlines()
    require(lines[-1:] == ["M30"], "钻孔文件缺结束标志")
    for line in lines[:-1]:
        if line in tools:
            tool = float(tools[line])
            continue
        coord = r"X(-?\d+\.\d+)Y(-?\d+\.\d+)"
        match = re.fullmatch(coord + "(?:G85" + coord + ")?", line)
        require(match and tool and (plated or not match[3]), "未知孔表格式")
        x, y, u, v = match.groups()
        a, b = (float(x), -float(y)), (float(u or x), -float(v or y))
        points.append((LineString([a, b]) if u else Point(a), tool))
    return points


def drills(raw, plated):
    return [(path.centroid, size) for path, size in drill_paths(raw, plated)]


def verify_outline(board, raw):
    lines = []
    for obj in gerber(raw).objects:
        require(obj.polarity_dark and type(obj).__name__ in ('Line', 'Arc'), '不支持的板框')
        segments = obj.approximate(max_error=0.0001, unit=MM) if type(obj).__name__ == 'Arc' else [obj]
        for segment in segments:
            for p in segment.to_primitives(unit=MM):
                require(type(p).__name__ == 'Line' and p.polarity_dark, '不支持的板框')
                lines.append(LineString([(p.x1, -p.y1), (p.x2, -p.y2)]))
    # Remove only floating-point noise from tessellated arc endpoints, not real gaps.
    edge = sh.line_merge(sh.union_all(lines, grid_size=1e-9))
    require(edge.is_ring and edge.hausdorff_distance(board.edge.exterior) < 0.001
            and abs(edge.length-board.edge.length) < 0.001, "导出板框与保存版不符")
    return sh.Polygon(edge.coords)


def datum(edge, holes, direction):
    """Ray from each locating hole toward the mouth, never nearest-edge distance."""
    require(len(holes) == 2 and edge.equals(edge.convex_hull)
            and all(edge.contains(p) for p in holes), '需凸板框内的两个定位孔')
    dx, dy = direction
    a, b = holes
    require((abs(dx), abs(dy)) in ((1, 0), (0, 1))
            and abs(a.distance(b)-5.78) <= 0.05
            and abs((a.x-b.x)*dx+(a.y-b.y)*dy) < 0.001, "孔距或插拔方向不符")
    span = edge.length
    distances = []
    for p in holes:
        cross = edge.boundary.intersection(LineString([p, (p.x+span*dx, p.y+span*dy)]))
        require(isinstance(cross, Point) and not cross.is_empty, "插拔方向板边不唯一")
        # Do not measure the mouth against a corner, a chamfer or a curved edge.
        require(cross.distance(edge.envelope.boundary) < 1e-6, '插拔方向未命中外框直边')
        distances.append(p.distance(cross))
    return distances


def mechanical(board, ref, identity, art):
    def report(state, facts, missing):
        return result("MECH", ref, state, facts, missing, "插头行程与外壳配合待核",
                      "按元件面核对板边、插拔包络和定位孔，实测两向插合", matingVerified=False)
    try:
        require(identity == HRO, "需精确匹配 HRO 料号、供应商编号和封装")
        part = board.parts[ref]
        require(part.get('layer', 1) == 1, '未支持底面安装的连接器')
        angle = part["angle"]
        require(angle in (0, 90, 180, 270), "未支持的安装角度")
        shapes = board.footprints[part["footprint"]]
        holes = []
        for (kind, _), value in shapes.items():
            if kind == "FILL" and value["layerId"] == 12:
                (circle,) = value["path"]
                shape, x, y, radius = circle
                require(shape == "CIRCLE" and abs(radius*MIL_MM*2-.6) < .001, "定位孔形状或尺寸不符")
                p = affinity.rotate(Point(xy(x, y)), -angle, origin=(0, 0))
                holes.append(affinity.translate(p, part["xMm"], part["yMm"]))
        pins = {n: s.centroid for _, n, _, layer, s in board.pad_primitives(part) if layer == 1}
        # On the component side A5 and B5 determine handedness. The contact
        # row lies on the inward side of the tooling holes.
        a, b = pins["A5"], pins["B5"]
        dx, dy = {0:(0,1), 90:(1,0), 180:(0,-1), 270:(-1,0)}[angle]
        require(abs((b.x-a.x)*dy-(b.y-a.y)*dx-3) < .05
                and all(abs((h.x-a.x)*dx+(h.y-a.y)*dy-1.27) < .05 for h in holes),
                "焊盘方向或定位孔基准不符")
        distances = datum(board.edge, holes, (dx, dy))
        facts = dict(orientationDeg=angle, outward=[dx, dy], holePitchMm=round(holes[0].distance(holes[1]), 4),
                     holesMm=[[round(h.x, 6), round(h.y, 6)] for h in holes], recommendedMm=5.79,
                     distanceMm=[round(d, 6) for d in distances],
                     deltaMm=[round(d-5.79, 6) for d in distances], toleranceMm=.05)
        if art is not None:
            require("GKO" in art and "Drill_NPTH_Through.DRL" in art, "缺同版板框或定位孔表")
            verify_outline(board, art["GKO"])
            npth = drills(art["Drill_NPTH_Through.DRL"], False)
            for h in holes:
                require(sum(h.distance(p)<.001 and abs(size-.6)<.001 for p, size in npth)==1,
                        "非金属定位孔与封装不符")
        facts["scope"] = "保存版与导出物" if art is not None else "仅保存版"
        return report(FAIL if any(abs(d-5.79) > .05+1e-9 for d in distances) else PASS, facts, [])
    except Exception as exc:
        return report(UNKNOWN, [], [str(exc)[:120]])


def classify(net, broken, bridge, near, edge, shield):
    if net != "GND":
        return "非地换层"
    if broken:
        return "唯一跨层连接"
    if bridge:
        return "孤岛连接"
    if shield:
        return "屏蔽约束保留"
    if near <= 3:
        return "局部回流待保留"
    if edge <= 2 and near >= 4:
        return "边缘精简候选"
    return "用途待查"


def opened(nodes, links, pads, skip):
    """Return pad partition, and copper component labels, after opening barrels."""
    parent = {n:n for n in nodes}

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for key, (a, b) in links.items():
        if key not in skip:
            parent[find(a)] = find(b)
    return [find(i) for i in pads], {i:find(i) for i in nodes}


def differences(left, right):
    def pairs(values):
        return sum(n*(n-1)//2 for n in Counter(values).values())
    return pairs(left)+pairs(right)-2*pairs(zip(left, right, strict=True))


def vias(board, art, shield, probes=None):
    verify_outline(board, art["GKO"])
    require(not any(re.fullmatch(r"G(?:P|L)?\d+L?", ext) for ext in art), "仅支持双层")
    layers, repaired = zip(*(copper(art[name]) for name in ("GTL","GBL")))
    nodes = {(side, j):shape for side, shapes in enumerate(layers) for j, shape in enumerate(shapes)}
    for shape in nodes.values():
        sh.prepare(shape)

    def locate(side, p):
        hits = [key for key, poly in nodes.items() if key[0]==side and poly.contains(p)]
        require(len(hits)==1, "孔或焊盘中心无法定位到唯一铜区")
        return hits[0]

    barrels, ground, pads, nets = {}, [], [], []
    for ref, part in board.parts.items():
        for ident, number, net, layer, shape in board.pad_primitives(part):
            p = shape.centroid
            require(number, "无脚号焊盘")
            if layer == 12:
                require(board.footprints[part["footprint"]]["PAD",ident].get("plated"), "未知通孔属性")
                barrels[("pad",ref,ident)] = (p, None)
            if net == "GND":
                ground.append((p, f"{ref}.{number}"))
            pads.append(locate(0, p))
            nets.append(net or ("NC",len(nets)))
    via = {}
    for (kind, ident), t in board.pcb.items():
        if kind == "VIA":
            require(t["viaType"]=="NORMAL" and t["netName"], "未知过孔或网络")
            p = Point(xy(t["centerX"], t["centerY"]))
            barrels[ident] = (p, t["holeDiameter"]*MIL_MM)
            via[ident] = t["netName"]
    pth = drills(art["Drill_PTH_Through.DRL"], True)
    require(len(pth)==len(barrels) and len(pth)<=512 and len(pads)<=2000, "孔数不符或超限")
    links = {}
    for key, (p, size) in barrels.items():
        hits = [i for i,(q,d) in enumerate(pth) if p.distance(q)<.001 and (size is None or abs(d-size)<.001)]
        require(len(hits)==1, "孔表与保存版不符")
        pth.pop(hits[0])
        links[key] = locate(0,p), locate(1,p)
    baseline, roots = opened(nodes, links, pads, set())
    require(not differences(nets, baseline), "导出铜层与保存版逐脚连接冲突")
    by_net = dict(zip(nets, baseline))
    items, candidates = [], set()
    for ident, net in via.items():
        a, b = links[ident]
        require(roots[a] == by_net.get(net), "过孔与网络不符或无焊盘依据")
        after, labels = opened(nodes, links, pads, {ident})
        count = differences(baseline, after)
        p = barrels[ident][0]
        distance, nearest = min(((p.distance(q),pin) for q,pin in ground), default=(None,None))
        edge = board.edge.boundary.distance(p)
        purpose = classify(net, count, labels[a]!=labels[b], distance, edge, shield)
        if purpose == "边缘精简候选":
            candidates.add(ident)
        items.append(dict(id=ident, net=net, xyMm=[round(p.x,4),round(p.y,4)], purpose=purpose,
                          nearestGround=nearest, groundMm=round(distance,3) if nearest else None,
                          edgeMm=round(edge,3), changedPairs=count))
    grounds = {i for i,n in via.items() if n=="GND"}
    groups = {}
    for name, skip in {"allGround":grounds, "edge":candidates, **(probes or {})}.items():
        require(skip <= grounds, "断开组含未知地孔")
        after, labels = opened(nodes, links, pads, skip)
        groups[name] = dict(count=len(skip), changedPairs=differences(baseline, after),
                            extraIslands=len(set(labels.values()))-len(set(roots.values())))
    if groups["edge"]["changedPairs"] or groups["edge"]["extraIslands"]:
        for item in items:
            if item["id"] in candidates:
                item["purpose"] = "成组断开有风险，保留"
    return result("09", "固定铜面过孔", UNKNOWN, items,
                  ["回流与屏蔽目标、工艺及实板验证"] if shield is None else ["回流、工艺及实板验证"],
                  "静态通断不代表阻抗、载流或 EMI", "候选仅供复核，禁止据此删孔，实际改动后重铺、重导、复验 DRC",
                  byNet=Counter(via.values()), pads=len(pads), pairs=len(pads)*(len(pads)-1)//2,
                  groups=groups, shieldStitching=shield, normalizedPours=sum(repaired), deletionApproved=False)
