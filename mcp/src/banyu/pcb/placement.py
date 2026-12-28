"""Translate a selected footprint, reporting separate geometric facts without ranking."""
from .contacts import changes
from collections import Counter
from shapely.geometry import box,LineString,Point
from shapely.affinity import translate
from shapely.ops import unary_union
import math

from pydantic import BaseModel, ConfigDict, Field, StrictFloat


class Offset(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    ref: str = Field(min_length=1, max_length=128)
    dx: StrictFloat
    dy: StrictFloat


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
    board=box(*(v/.0254 for v in data["boardBounds"]))
    def gap(items):
        return min(items,default=None)
    others=[o for o in rows if not (o["kind"] in ("component","pad") and o.get("ref")==ref)]
    bodies=gap((body.distance(box(*o["bbox"])),o["id"]) for o in others
               if o["kind"]=="component" and o["layer"]==part["layer"] and o["bbox"])
    holes=gap((envelope.distance(box(*o["bbox"])),o["id"]) for o in others if o["kind"]=="hole" and o["bbox"])
    blocked=[o["id"] for o in others if o["kind"]=="constraint" and
             (not o["bbox"] or envelope.intersects(box(*o["bbox"])))]
    nearest=None
    if len(pads)*len(others)>2_000_000:
        raise ValueError("placement comparison budget exceeded")
    for p in pads:
        for o in others:
            fill = o['kind']=='copper' and o.get('primitiveType')=='FILL' and o.get('fillStyle')=='SOLID'
            if not fill and o['kind'] not in ('trace','pad','via'):
                continue
            if not o['bbox'] or (p['net'] and o['net']==p['net']):
                continue
            # Native through vias may have no layerId. Conservatively include every via.
            if o["kind"]!="via" and 12 not in (p["layer"],o["layer"]) and p["layer"]!=o["layer"]:
                continue
            if o["kind"]=="trace":
                lower=land[p["id"]].distance(LineString([o["start"],o["end"]]))-o["width"]/2
            else:
                lower=land[p["id"]].distance(box(*o["bbox"])) - (o["width"]/2 if fill else 0)
            candidate=(lower,p["id"],o["id"])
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
                nearestBodyMil=bodies,nearestHoleMil=holes,nearestForeignCopperMil=nearest,links=spans,
                missingOutlines=[o["id"] for o in others if o["kind"]=="component" and not o["bbox"]],
                blocked=blocked,returnPath="unknown",mechanicalFit="unknown")


def project_board(data, proposal):
    """All displacements share one initial board. Never relocate fixed tracks or pours."""
    plan = Placement.model_validate(proposal)
    offsets = {m.ref: (m.dx, m.dy) for m in plan.moves}
    if len(offsets) != len(plan.moves) or any(s.ref not in offsets for s in plan.links):
        raise ValueError('duplicate displacement or unbound link')
    rows = []
    work = 0
    for obj in data['objects']:
        if obj['kind'] in ('component', 'pad') and obj.get('ref') in offsets:
            if obj['locked'] or obj.get('grouped') or not obj['bbox']:
                raise ValueError('locked, grouped or missing geometry: ' + obj['id'])
            if obj['kind'] == 'pad':
                work += len(data['objects'])
                if work > 2_000_000:
                    raise ValueError('placement comparison budget exceeded')
            dx, dy = offsets[obj['ref']]
            if max(abs(dx), abs(dy)) > 1e7:
                raise ValueError('offset outside numeric range')
            obj = dict(obj, x=obj['x'] + dx, y=obj['y'] + dy,
                       bbox=[v + d for v, d in zip(obj['bbox'], (dx,dy,dx,dy), strict=True)])
        rows.append(obj)
    projected = dict(data, objects=rows)
    results = []
    for ref in offsets:
        pairs = [(s.pin, s.other, s.other_pin) for s in plan.links if s.ref == ref]
        results.append(preview(projected, ref, 0, 0, pairs))
    return projected, dict(contactChanges=changes(data, projected), positions=results, units='mil', method='simultaneous_translation',
                limits='Body and board boxes only. Foreign pad/via and solid fill boxes, straight tracks only. '
                       'contactChanges compares nominal saved objects before rerouting. Link trace contacts describe the start pad only. Nominal end cap margin uses its default '
                       'inscribed circle, ignoring drill, offsets and layer overrides. Negative does not imply disconnection. '
                       'otherTraceEndsAtNearest counts other same-net same-layer straight tracks ending exactly '
                       'there, null on a tie. Zero does not mean electrically open. '
                       'Region boxes flag possible overlap, not rule priority. No pours, arcs, silk, '
                       'rerouting, connectivity, mechanical clearance or DRC verdict. Null means unknown.')


def project_moves(data, proposal):
    return project_board(data, proposal)[1]
