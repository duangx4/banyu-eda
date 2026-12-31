"""Translate a selected footprint, reporting separate geometric facts without ranking."""
from .contacts import changes, geometry
from .extract import _bbox, _path_points
from collections import Counter
from shapely.geometry import box,LineString,Point
from shapely.affinity import scale, translate
from ..easyeda.board import board_outline, outline, place_geometry
from ..core.values import MIL_MM
from shapely.ops import unary_union
import math

from pydantic import BaseModel, ConfigDict, Field, StrictFloat


class Offset(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    ref: str = Field(min_length=1, max_length=128)
    dx: StrictFloat
    dy: StrictFloat
    rotation_deg: StrictFloat = Field(default=0, ge=-360, le=360)


class Span(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ref: str = Field(min_length=1, max_length=128)
    pin: str = Field(min_length=1, max_length=128)
    other: str = Field(min_length=1, max_length=128)
    other_pin: str = Field(min_length=1, max_length=128)


class Placement(BaseModel):
    model_config = ConfigDict(extra='forbid')
    moves: list[Offset] = Field(min_length=1, max_length=16)
    links: list[Span] = Field(default_factory=list, max_length=32)


def trace_contacts(pad, point, objects):
    """Nominal geometry only. Report every center hit, without selecting a route."""
    shape = pad.get('shape') or {}
    sizes = shape.get('width'), shape.get('height')
    radius = None
    if (shape.get('padType') in ('RECT', 'OVAL', 'ELLIPSE') and
            all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in sizes)):
        radius = min(sizes) / 2
    # Count exact line endpoint coincidences only. Avoid mistaking an internal
    # segmentation point for a free cap, without inferring copper connectivity.
    endpoints = Counter()
    hits = []
    nearest_keys = []
    for trace in objects:
        if (trace['kind'] != 'trace' or trace['net'] != pad['net']
                or pad['layer'] not in (12, trace['layer'])):
            continue
        ends = (tuple(trace['start']), tuple(trace['end']))
        endpoints.update((trace['layer'], xy) for xy in set(ends))
        line = LineString(ends)
        offset = line.distance(point)
        half = trace['width'] / 2
        if offset >= half:
            continue
        along = line.project(point) if line.length else 0
        distances = [point.distance(Point(x)) for x in ends]
        end = min(distances)
        nearest = [xy for xy, d in zip(ends, distances) if abs(d-end) <= 1e-8]
        nearest_keys.append((trace['layer'], nearest[0]) if len(nearest)==1 else None)
        hits.append(dict(id=trace['id'], layer=trace['layer'],
                         projection='interior' if 0 < along < line.length else 'endpoint',
                         centerOffsetMil=round(offset, 6), nearestEndMil=round(end, 6),
                         nominalEndCapMarginMil=None if radius is None else round(radius-end-half, 6)))
    for hit, key in zip(hits, nearest_keys, strict=True):
        hit['otherTraceEndsAtNearest'] = endpoints[key]-1 if key is not None else None
    return hits


def _body(part):
    paths = part.get('outlinePaths')
    if paths and len(paths)==1 and part.get('angle') is not None:
        try:
            pose = dict(part, xMm=part['x']*MIL_MM, yMm=-part['y']*MIL_MM)
            area = place_geometry(outline(paths[0]), pose)
            return scale(area, 1/MIL_MM, -1/MIL_MM, origin=(0,0)), True
        except (ValueError, TypeError):
            pass
    return box(*part['bbox']), False


def board_shape(data):
    paths = [o['paths'][0] for o in data['objects'] if o['kind'] == 'outline']
    if paths:
        path, = paths
        return scale(board_outline(path), 1/MIL_MM, -1/MIL_MM, origin=(0, 0))
    return box(*(v/MIL_MM for v in data['boardBounds']))


def preview(data,ref,dx,dy,links):
    rows=data["objects"]
    part,=[o for o in rows if o["kind"]=="component" and o["ref"]==ref]
    if part["locked"] or part["grouped"] or not part["bbox"] or not all(math.isfinite(v) and abs(v) <= 1e7 for v in (dx,dy)):
        raise ValueError("ineligible footprint")
    pads=[o for o in rows if o["kind"]=="pad" and o["parentId"]==part["id"]]
    if not pads or any(o["locked"] for o in pads):
        raise ValueError("protected or missing pads")
    body=translate(box(*part["bbox"]),dx,dy)
    land={p["id"]:translate(box(*p["bbox"]),dx,dy) for p in pads}
    envelope=unary_union([body,*land.values()])
    board = board_shape(data)
    def gap(items):
        return min(items,default=None)
    others=[o for o in rows if not (o["kind"] in ("component","pad","hole") and o.get("ref")==ref)]
    body_shape, body_exact = _body(part)
    body_shape = translate(body_shape, dx, dy)
    bodies=gap((body_shape.distance(shape),o['id'],'outline' if body_exact and exact else 'outer_bound')
               for o in others if o['kind']=='component' and o['layer']==part['layer'] and o['bbox']
               for shape,exact in [_body(o)])
    holes=gap((envelope.distance(box(*o["bbox"])),o["id"]) for o in others if o["kind"]=="hole" and o["bbox"])
    blocked=[o["id"] for o in others if o["kind"]=="constraint" and
             (not o["bbox"] or envelope.intersects(box(*o["bbox"])))]
    nearest=None
    if len(pads)*len(others)>2_000_000:
        raise ValueError("placement comparison budget exceeded")
    parts = {o['id']:o for o in rows if o['kind']=='component'}
    layers = set(data.get('copperLayers') or [1,2])
    obstacles = []
    for o in others:
        fill = o['kind']=='copper' and o.get('primitiveType')=='FILL' and o.get('fillStyle')=='SOLID'
        if (fill or o['kind'] in ('trace','pad','via')) and o['bbox']:
            _, shape, radius, exact = geometry(o, parts, layers)
            obstacles.append((o,shape,o['width']/2 if fill else radius,exact))
    for p in pads:
        _, core, r, known = geometry(p, parts, layers)
        core = translate(core, dx, dy)
        for o, shape, radius, exact in obstacles:
            if p['net'] and o['net']==p['net']:
                continue
            # Native through vias may have no layerId. Conservatively include every via.
            if o["kind"]!="via" and 12 not in (p["layer"],o["layer"]) and p["layer"]!=o["layer"]:
                continue
            lower=core.distance(shape)-r-radius
            candidate=(lower,p['id'],o['id'],'nominal' if known and exact else 'outer_bound')
            if nearest is None or candidate < nearest:
                nearest=candidate
    spans=[]
    for pin,other,number in links:
        p,=[o for o in pads if o["pin"]==pin]
        q,=[o for o in others if o["kind"]=="pad" and o["ref"]==other and o["pin"]==number]
        if not p["net"] or p["net"]!=q["net"]:
            raise ValueError("link mismatch")
        pt=Point(p["x"]+dx,p["y"]+dy)
        contacts=trace_contacts(p,pt,others)
        spans.append(dict(net=p["net"],start=p["id"],end=q["id"],straightMil=pt.distance(Point(q["x"],q["y"])),
                          centerOnTraces=[t["id"] for t in contacts],traceContacts=contacts))
    return dict(boardBoxContains=board.covers(envelope),ref=ref,x=part["x"]+dx,y=part["y"]+dy,boardBoxGapMil=board.boundary.distance(envelope) if board.contains(envelope) else 0,
                nearestBodyMil=bodies[:2] if bodies else None,nearestBodyBasis=bodies[2] if bodies else None,
                nearestHoleMil=holes,nearestForeignCopperMil=nearest[:3] if nearest else None,links=spans,
                nearestForeignCopperBasis=nearest[3] if nearest else None,
                missingOutlines=[o["id"] for o in others if o["kind"]=="component" and not o["bbox"]],
                blocked=blocked,returnPath="unknown",mechanicalFit="unknown")


def rotated(obj, part, move):
    # Pad centres already include the bottom reflection; local outlines do not.
    angle = (part['angle'] + move.rotation_deg) % 360
    x, y = part['x'] + move.dx, part['y'] + move.dy
    if part['layer'] not in (1, 2) or not math.isfinite(angle):
        raise ValueError('invalid component pose')
    if obj['kind'] == 'component':
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        points = []
        for path in part.get('outlinePaths') or []:
            if not path or (path[0] != 'R' and any(isinstance(v,str) and v!='L' for v in path)):
                raise ValueError('unsupported local outline')
            for a,b in _path_points(path):
                if part['layer']==2:
                    b = -b
                points.append((x+c*a-s*b, y+s*a+c*b))
        bounds = _bbox(points)
        if not bounds or not all(map(math.isfinite,bounds)):
            raise ValueError('invalid local outline')
        return dict(part, x=x, y=y, angle=angle, bbox=bounds)
    if obj['parentId'] != part['id']:
        raise ValueError('invalid footprint child')
    if obj['kind'] == 'pad' and (type(obj.get('angle')) not in (float,int) or not math.isfinite(obj['angle'])):
        raise ValueError('invalid pad pose')
    c, s = math.cos(math.radians(move.rotation_deg)), math.sin(math.radians(move.rotation_deg))
    a, b = obj['x']-part['x'], obj['y']-part['y']
    pad = dict(obj, x=x+c*a-s*b, y=y+s*a+c*b)
    if obj['kind'] == 'hole':
        x,y,r = pad['x'],pad['y'],pad['holeDiameter']/2
        return dict(pad, bbox=[x-r,y-r,x+r,y+r])
    _, core, r, exact = geometry(pad, {part['id']:dict(part, angle=angle)}, {1,2})
    if not exact or not math.isfinite(r) or not all(map(math.isfinite,core.bounds)):
        raise ValueError('unsupported rotated pad geometry')
    left,bottom,right,top = core.bounds
    return dict(pad, bbox=[left-r,bottom-r,right+r,top+r])


def transform_board(data, proposal):
    """All displacements share one initial board. Never relocate fixed tracks or pours."""
    plan = Placement.model_validate(proposal)
    offsets = {m.ref: m for m in plan.moves}
    parts = {o['ref']:o for o in data['objects'] if o['kind']=='component'}
    rotating = {m.ref for m in plan.moves if m.rotation_deg % 360}
    if any(ref not in parts for ref in offsets):
        raise ValueError('unknown component in moves')
    if len(offsets) != len(plan.moves) or any(s.ref not in offsets for s in plan.links):
        raise ValueError('duplicate displacement or unbound link')
    rows = []
    work = 0
    for obj in data['objects']:
        if obj['kind'] in ('component', 'pad', 'hole') and obj.get('ref') in offsets:
            if obj['kind'] == 'hole' and obj.get('holeShape') != 'round':
                rows.append(obj)  # Unlocated cutout remains unchecked in the projected screen.
                continue
            if obj['locked'] or obj.get('grouped') or not obj['bbox']:
                raise ValueError('locked, grouped or missing geometry: ' + obj['id'])
            if obj['kind'] == 'pad':
                work += len(data['objects'])
                if work > 2_000_000:
                    raise ValueError('placement comparison budget exceeded')
            move = offsets[obj['ref']]
            dx, dy = move.dx, move.dy
            if max(abs(dx), abs(dy)) > 1e7:
                raise ValueError('offset outside numeric range')
            if move.ref in rotating:
                rows.append(rotated(obj, parts[move.ref], move))
                continue
            obj = dict(obj, x=obj['x'] + dx, y=obj['y'] + dy,
                       bbox=[v + d for v, d in zip(obj['bbox'], (dx,dy,dx,dy), strict=True)])
        rows.append(obj)
    return dict(data, objects=rows), plan, rotating


def project_board(data, proposal):
    projected, plan, rotating = transform_board(data, proposal)
    rows = projected['objects']
    saved_pads = {p['id']:p for p in data['objects'] if p['kind']=='pad'}
    results = []
    for move in plan.moves:
        ref = move.ref
        pairs = [(s.pin, s.other, s.other_pin) for s in plan.links if s.ref == ref]
        results.append(preview(projected, ref, 0, 0, pairs))
        for link in results[-1]['links']:
            a, b = saved_pads[link['start']], saved_pads[link['end']]
            saved = math.hypot(a['x']-b['x'], a['y']-b['y'])
            link.update(savedStraightMil=saved, deltaStraightMil=link['straightMil']-saved,
                        savedPadLayers=[a['layer'], b['layer']])
        if ref in rotating:
            part = next(o for o in rows if o['kind']=='component' and o['ref']==ref)
            results[-1].update(angleDeg=part['angle'], bbox=part['bbox'],
                pads=[{k:p[k] for k in ('id','pin','x','y','bbox')} for p in rows
                      if p['kind']=='pad' and p['parentId']==part['id']])
    return projected, dict(contactChanges=changes(data, projected), positions=results, units='mil', method='simultaneous_rigid_motion' if rotating else 'simultaneous_translation',
                limits='Board, hole and constraint checks use boxes against saved geometry (rounded board edges use inscribed chords). Body gaps use single closed linear outlines, otherwise boxes. Nominal pad, normal via and straight trace gaps; boxes for solid fills and unsupported shapes. '
                       'contactChanges compares nominal saved objects before rerouting. Link trace contacts describe the start pad only. Nominal end cap margin uses its default '
                       'inscribed circle, ignoring drill, offsets and layer overrides. Negative does not imply disconnection. '
                       'otherTraceEndsAtNearest counts other same-net same-layer straight tracks ending exactly '
                       'there, null on a tie. Zero does not mean electrically open. '
                       'Region boxes flag possible overlap, not rule priority. No pours, arcs, silk, '
                       'rerouting, connectivity, mechanical clearance or DRC verdict. Null means unknown.')


def project_moves(data, proposal):
    return project_board(data, proposal)[1]
