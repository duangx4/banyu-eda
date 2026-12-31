"""Optional two-layer CAM evidence from a single, explicitly named native export."""
from collections import Counter
from hashlib import sha256
from itertools import product
from math import floor
from pathlib import Path

from gerbonara.utils import MM
from pydantic import BaseModel, ConfigDict, Field, StrictFloat
import shapely as sh

from ..core.values import MIL_MM, require
from ..easyeda.board import xy
from ..knowledge.exports import read, reason, verified_artwork
from ..knowledge.fabrication import gerber, mechanical, verify_outline
from ..knowledge.guide import SOURCES
from ..knowledge.review import saved_parts
from ..schematic.drawing import page_objects
from ..workspace.project import stable_read
from .cam import SIDES, Drills, Face, fixed_slots, pads_of, shapes, surface
from .decoupling import decoupling, reference_groups
from .signal_paths import signal_paths as project_paths
from .surfaces import reference, stencil


class SilkLimits(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    window_mm: StrictFloat | None = Field(default=None, gt=0, le=100)
    exposed_pad_mm: StrictFloat | None = Field(default=None, gt=0, le=100)


# surface() accepts only the native absolute metric 4.5 dialect.
GRID_MM = .00001


def _track_key(a, b, width):
    ends = sorted(tuple(round(v / GRID_MM) for v in pt) for pt in (a, b))
    return (*ends, round(width / GRID_MM))


def _track_candidates(a, b, width):
    # At exactly half a unit either export rounding direction is possible.
    def ticks(mm):
        value = mm / GRID_MM
        low = floor(value)
        if abs(value - low - .5) <= 1e-7:
            return low, low + 1
        return (round(value),)

    for x, y, u, v, w in product(*(ticks(n) for n in (*a, *b, width))):
        yield (*sorted(((x, y), (u, v))), w)


def _check_tracks(board, art):
    counts = {}
    for side, key in ((1, 'GTL'), (2, 'GBL')):
        data = surface(art, side, 'L')
        require(all(data.count(mark) == 1 for mark in
                    (b'G04 Copper Start*', b'G04 Track Start*', b'G04 Track End*')), '缺少唯一的原生走线块')
        header, rest = data.split(b'G04 Copper Start*')
        block, _ = rest.split(b'G04 Track Start*')[1].split(b'G04 Track End*')
        found = Counter()
        for obj in gerber(header + block + b'M02*').objects:
            pieces = list(obj.to_primitives(unit=MM))
            require(obj.polarity_dark and pieces, '走线块含负极性或空图元')
            for p in pieces:
                require(type(p).__name__ == 'Line' and p.polarity_dark, '走线块含未支持图元')
                require(p.width > 0 and abs(p.width - round(p.width, 5)) <= 1e-12, '走线光圈精度未支持')
                found[_track_key((p.x1, -p.y1), (p.x2, -p.y2), p.width)] += 1
        expected = Counter()
        for (kind, _), t in board.pcb.items():
            if kind != 'LINE' or t['layerId'] != side:
                continue
            choices = _track_candidates(xy(t['startX'], t['startY']), xy(t['endX'], t['endY']), t['width'] * MIL_MM)
            matches = {k for k in choices if k in found}
            require(len(matches) == 1, key + ' 走线坐标或宽度不符、量化对应不唯一')
            expected[matches.pop()] += 1
        require(found == expected, key + ' 走线端点、宽度或重数不符')
        counts[key] = found.total()
    return counts


def _distances(ink, shapes, limit, labels=None):
    require(not ink.is_empty and len(shapes) > 0, '丝印或测量对象为空')
    gaps = sh.distance(ink, shapes)
    require(all(gaps >= 0), '净距无效')
    order = gaps.argsort(kind='stable')
    nearest = int(order[0])
    examples = []
    for j in order[:6]:
        x, y = shapes[j].centroid.coords[0]
        row = dict(atGerberMm=[round(x, 6), round(-y, 6)], gapMm=round(float(gaps[j]), 6))
        row['relation'] = ('separated' if gaps[j] > 0 else
                           'intersecting' if ink.intersection(shapes[j]).area > 0 else 'touching')
        if labels is not None:
            row['pad'] = labels[j]
        examples.append(row)
    hits = sum(ink.intersection(m).area > 0 for m, d in zip(shapes, gaps) if d == 0)
    result = dict(minimumGapMm=round(float(gaps[nearest]), 6), nearest=examples,
                  intersecting=hits, touching=int((gaps == 0).sum()) - hits)
    if limit is not None:
        result.update(screenMm=limit, positiveBelowScreen=int(((gaps > 0) & (gaps < limit - 1e-12)).sum()))
    return result


def _exposed(ink, masks, face, limit):
    openings = sh.union_all(masks)
    exposed = {name: pad.intersection(openings) for name, pad in face.flashes.items()}
    visible = {name: pad for name, pad in exposed.items() if pad.area > 0}
    require(visible, '未找到开窗内的焊盘铜')
    return dict(status='geometry_only', pads=len(visible), withoutOpening=len(exposed)-len(visible),
                **_distances(ink, list(visible.values()), limit, list(visible)))


def _clearance(art, side, outline, face, failure, limits):
    ink = sh.union_all(shapes(surface(art, side, 'O')))
    masks = shapes(surface(art, side, 'S'))
    gaps = _distances(ink, masks, limits.window_mm)
    outside = ink.difference(outline)
    edge = dict(outsideAreaMm2=round(outside.area, 7), extendsOutside=outside.area > 0,
                minimumGapMm=round(ink.distance(outline.boundary), 6))
    if edge['extendsOutside']:
        x, y = outside.representative_point().coords[0]
        edge['exampleGerberMm'] = [round(x, 6), round(-y, 6)]
    return dict(windows=len(masks), atGerberMm=gaps['nearest'][0]['atGerberMm'],
                intersectingWindows=gaps.pop('intersecting'), touchingWindows=gaps.pop('touching'), **gaps,
                boardEdge=edge, exposedPads=failure or _attempt(_exposed, ink, masks, face, limits.exposed_pad_mm),
                scope='同面全丝印对阻焊开窗、开窗内焊盘铜和板框中心线分列；Gerber 毫米、Y 向上。正净距筛查仅用输入值，不含套印或成品公差')


def _attempt(fn, *args):
    try:
        return fn(*args)
    except Exception as error:
        return dict(status='unchecked', reason=reason(error))


def _connector_identities(plan, board):
    names = {name for name in plan['files'] if name.lower().endswith('.esch2')}
    pages = plan.get('sheetIds')
    if pages is None:
        sheet, = names
        pages = {sheet: plan['sheetId']}
    require(names and pages.keys() == names and len(set(pages.values())) == len(names), '图页集合不一致')
    candidates, occurrences, identities = set(), Counter(), {}
    for sheet, sheet_id in pages.items():
        data = stable_read(Path(plan['root']) / sheet)
        require(sha256(data).hexdigest() == plan['files'][sheet], '图页已改变')
        objects = page_objects(data, sheet_id)
        ambiguous = set()
        parts, refs = saved_parts(board, objects, data, ambiguous)
        candidates.update(refs)
        # PCB footprint candidates are returned even on sheets without the part.
        for (kind, _), row in objects.items():
            if kind != 'ATTR' or row.get('key') != 'Designator' or ('COMPONENT', row.get('parentId')) not in objects:
                continue
            ref = row.get('value')
            occurrences[ref] += 1
            if ref in refs and ref not in ambiguous:
                identities[ref] = parts[ref]['verified']
    return {ref: identities.get(ref, ()) if occurrences[ref] == 1 else () for ref in sorted(candidates)}


def _mechanics(plan, board, art, pads, drills, blocked):
    identities = _connector_identities(plan, board)
    refs = list(identities)
    connectors = []
    for ref in refs[:16]:
        identity = identities[ref]
        item = mechanical(board, ref, identity, art)
        item['fixedSlots'] = blocked or _attempt(fixed_slots, board, ref, identity, art, pads, drills)
        connectors.append(item)
    return dict(connectors=connectors, truncated=len(refs)>16, source=SOURCES['MECH'],
                scope='仅精确匹配的顶面接口；定位孔到插拔方向直边与固定槽分列，未查成品公差或实配')


def _specialties(plan, board, art, unknown, reference_net, signal_nets, pairs, outline, limits, paths):
    silk = {}
    pads, drills, blocked = {}, None, None
    try:
        pads = pads_of(board)
        drills = Drills(board, art, pads, unknown)
    except Exception as error:
        blocked = dict(status='unchecked', reason=reason(error))
    faces, references, paste, areas = {}, {}, {}, {}
    if paths and signal_nets is None:
        signal_nets = list(dict.fromkeys(p.net for p in paths if p.net.strip() and p.net != reference_net))
    for s, name in SIDES.items():
        failure = blocked
        if not failure:
            try:
                faces[s] = Face(art, s, pads)
            except Exception as error:
                failure = dict(status='unchecked', reason=reason(error))
        silk[name] = _attempt(_clearance, art, s, outline, faces.get(s), failure, limits)
        paste[name] = failure or _attempt(stencil, art, faces[s], drills)
        references[SIDES[3-s]] = failure or _attempt(reference, board, faces[s], drills, reference_net, signal_nets, areas)
    # The legacy top-level rows always describe top tracks against bottom copper.
    result = dict(silk=silk, stencil=paste, drillMapping=blocked or dict(status='geometry_only', **drills.counts),
                  mechanical=_attempt(_mechanics, plan, board, art, pads, drills, blocked),
                  referenceCopper=dict(references['top'], bySignalSide=references))
    if reference_net is not None:
        result['referenceCopper']['postDrillGroups'] = blocked or _attempt(
            reference_groups, faces, drills, reference_net)
    if paths is not None:
        result['referenceCopper']['paths'] = blocked or _attempt(
            project_paths, board, paths, pads, faces, drills, areas, reference_net, signal_nets)
    if pairs is not None:
        result['decoupling'] = blocked or _attempt(decoupling, board, pairs, pads, faces, drills)
    return result


def inspect(root, plan, board, native, reference_net, signal_nets, decoupling_pairs=None, silk_limits=None, signal_paths=None):
    result = dict(status='unverified', sourceAuthenticated=False, fabricationApproved=False, applied=False)
    try:
        raw = read(root, native, '.json')
        unknown = []
        art, digest = verified_artwork(raw, plan, unknown)
        outline = verify_outline(board, art['GKO'])
        tracks = _check_tracks(board, art)
        limits = SilkLimits.model_validate(silk_limits if silk_limits is not None else {})
        evidence = _specialties(plan, board, art, unknown, reference_net, signal_nets, decoupling_pairs, outline, limits, signal_paths)
        require(raw == read(root, native, '.json'), '导出记录读取期间发生变化')
        result.update(status='partial', binding='digest_match_only', gerberSha256=digest,
                      projectSha256=plan['projectSha256'], pcbSha256=board.digest, trackCounts=tracks,
                      trackGridMm=dict(endpoint=GRID_MM, width=GRID_MM), **evidence,
                      unchecked=['钻孔与钢网工艺能力、装配、制造公差、实物与实际电流路径'])
    except Exception as error:
        result.update(reason=reason(error), nextAction='核对工程与导出来源，用官方 CLI 在新副本重导。')
    return result
