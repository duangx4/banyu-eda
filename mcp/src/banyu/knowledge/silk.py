"""Read positive Gerber artwork, evaluate in mm, render from actual contours."""
import math
import warnings

from gerbonara import GerberFile
from gerbonara.utils import MM
import shapely as sh
from shapely.affinity import rotate
from shapely.geometry import Point, Polygon, LineString, box

from .checks import PASS, FAIL, UNKNOWN, NA, result


def contour(p):
    kind = type(p).__name__
    if kind == "Circle":
        return Point(p.x, p.y).buffer(p.r, 96)
    if kind == "Rectangle":
        rect = box(p.x-p.w/2, p.y-p.h/2, p.x+p.w/2, p.y+p.h/2)
        return rotate(rect, p.rotation, use_radians=True)
    if kind == "Line":
        return LineString([(p.x1, p.y1), (p.x2, p.y2)]).buffer(p.width/2, 96)
    if kind == "Arc":
        a = math.atan2(p.y1-p.cy, p.x1-p.cx)
        b = math.atan2(p.y2-p.cy, p.x2-p.cx)
        sign = -1 if p.clockwise else 1
        sweep = sign * ((sign*(b-a)) % math.tau or math.tau)
        radius = math.hypot(p.x1-p.cx, p.y1-p.cy)
        steps = max(96, math.ceil(abs(sweep)*math.sqrt(radius/0.0016)))
        angles = (a+sweep*i/steps for i in range(steps+1))
        return LineString([(p.cx+radius*math.cos(t), p.cy+radius*math.sin(t))
                           for t in angles]).buffer(p.width/2, 96)
    if kind == "ArcPoly":
        return Polygon(p.approximate_arcs(0.0002).outline)
    raise ValueError("未支持图元 " + kind)


def layer(raw):
    if not isinstance(raw, bytes):
        raise ValueError("缺少原始 Gerber 字节")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        gerber = GerberFile.from_string(raw.decode("utf-8-sig"))
    polygons = []
    for obj in gerber.objects:
        pieces = list(obj.to_primitives(unit=MM))
        if not obj.polarity_dark or not pieces or any(not p.polarity_dark for p in pieces):
            raise ValueError("缺笔画或存在负极性")
        shapes = [contour(p) for p in pieces]
        if any(not s.is_valid or s.is_empty or not s.area for s in shapes):
            raise ValueError("图元几何无效")
        polygons.append(sh.union_all(shapes))
    if not polygons:
        raise ValueError("空层")
    return polygons


def overlay(path, target, ink, windows):
    """Local crop, same Y axis as Gerber. Red is actual intersection."""
    from PIL import Image, ImageDraw
    x, y = target.centroid.coords[0]
    x0, y0, x1, y1 = target.bounds
    span = max(x1-x0, y1-y0, 1.5) + 2
    crop = box(x-span/2, y-span/2, x+span/2, y+span/2)
    image = Image.new("RGB", (640, 640), "#112438")

    def paint(geometry, color):
        mask = Image.new("L", image.size)
        draw = ImageDraw.Draw(mask)
        for p in sh.get_parts(geometry.intersection(crop)):
            if p.geom_type != "Polygon":
                continue
            for ring, fill in [(p.exterior, 255)] + [(r, 0) for r in p.interiors]:
                draw.polygon([(320+(u-x)*640/span, 320-(v-y)*640/span) for u, v in ring.coords], fill)
        image.paste(color, mask=mask)

    paint(windows, "#47b9b1")
    paint(ink, "#ffecbe")
    paint(ink.intersection(windows), "#ff4848")
    image.save(path)


def check_layers(artifacts, side, centers=None, labels=None, output=None):
    """Only pair like sides within a single verified export. None means unavailable."""
    def report(state, facts, missing, **details):
        return result("08", side, state, facts, missing, "可能裁字或损失标记",
                      "同版重导并叠看局部，另核焊盘工艺间距", **details)

    if side not in ("top", "bottom"):
        return report(UNKNOWN, [], ["板面"])
    silk, mask = ("GTO", "GTS") if side == "top" else ("GBO", "GBS")
    if artifacts is None:
        return report(UNKNOWN, [], ["版本与同侧图层"])
    if artifacts.get(silk) is False:
        return report(NA, "设计明确无该面丝印", [])
    if not artifacts.get(silk) or not artifacts.get(mask):
        return report(UNKNOWN, [], [k for k in (silk, mask) if not artifacts.get(k)])
    try:
        strokes, windows = layer(artifacts[silk]), layer(artifacts[mask])
    except (ValueError, TypeError, SyntaxError, KeyError, IndexError, ArithmeticError,
            Warning, sh.errors.GEOSException, NotImplementedError) as exc:
        return report(UNKNOWN, [], ["图形还原失败 " + str(exc)[:150]])
    ink = sh.union_all(strokes)
    near, hits, uncertain = [], [], []
    for i, opening in enumerate(windows, 1):
        gap = ink.distance(opening)
        if gap > 0.06:
            continue
        pads = [k for k, point in (centers or {}).items() if opening.centroid.distance(point) < 0.001]
        entry = dict(layer=f"{silk}/{mask}", aperture=i, pad=pads[0] if len(pads) == 1 else None,
                     gap_mm=round(gap, 6))
        overlap = ink.intersection(opening)
        if overlap.is_empty or not overlap.area:
            (uncertain if gap <= 0.0005 else near).append(entry)
            continue
        entry.update(area_mm2=round(overlap.area, 8),
                     bounds_mm=[round(x, 5) for x in overlap.bounds],
                     strokes=[j for j, s in enumerate(strokes, 1) if s.intersection(opening).area > 0],
                     labelCandidates=[k for k, rect in (labels or {}).items() if rect.intersects(overlap)])
        # A sub-resolution sliver cannot establish a definite overlap.
        if overlap.buffer(-0.0005).is_empty:
            uncertain.append(entry)
            continue
        hits.append(entry)
        if output is not None:
            name = f"{silk}-{mask}-{i}.png"
            overlay(output / name, opening, ink, sh.union_all(windows))
            entry["image"] = name
    return report(FAIL if hits else UNKNOWN if uncertain else PASS, hits,
                  ["边界需高精度复核"] if uncertain else [], near=near, boundary=uncertain,
                  windowCount=len(windows), objectCount=len(strokes), scope="仅已给图形与开窗的名义相交")
