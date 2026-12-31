"""Filter an M8 board snapshot and render its selected PCB geometry."""

from collections import Counter
import math


MAX_LIMIT = 250


def _numbers(value, size):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        return None
    if any(type(item) not in (int, float) for item in value):
        return None
    try:
        values = tuple(float(item) for item in value)
    except OverflowError:
        return None
    return values if all(map(math.isfinite, values)) else None


def _box(value):
    box = _numbers(value, 4)
    if box and box[0] <= box[2] and box[1] <= box[3]:
        return box
    return None


def _overlaps(first, second):
    return (
        first[0] <= second[2] and first[2] >= second[0]
        and first[1] <= second[3] and first[3] >= second[1]
    )


def _bounds(objects):
    boxes = [box for obj in objects if (box := _box(obj.get("bbox"))) is not None]
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes), min(box[1] for box in boxes),
        max(box[2] for box in boxes), max(box[3] for box in boxes),
    )


def _trace_points(obj):
    start = _numbers(obj.get("start"), 2)
    end = _numbers(obj.get("end"), 2)
    return (start, end) if start and end else None


def _net_topology(net, objects, page):
    kinds = Counter(obj.get("kind") for obj in objects)
    incidences = Counter()
    for obj in objects:
        layer = obj.get("layer")
        if obj.get("kind") != "trace" or type(layer) not in (int, str) or layer == "":
            continue
        points = _trace_points(obj)
        if points and points[0] != points[1]:
            for x, y in points:
                incidences[(layer, x, y)] += 1

    endpoints = []
    for obj in page:
        if obj.get("kind") != "pad":
            continue
        endpoint = {key: obj.get(key) for key in ("id", "ref", "pin", "layer", "x", "y")}
        point = _numbers((endpoint["x"], endpoint["y"]), 2)
        layer = endpoint["layer"]
        endpoint["coincidentTraceEnds"] = (
            incidences[(layer, *point)]
            if point and type(layer) in (int, str) and layer != "" else None
        )
        endpoints.append(endpoint)

    return {
        "net": net,
        "membershipSource": "snapshot.net",
        "countScope": "entire_net",
        "padCount": kinds["pad"],
        "traceCount": kinds["trace"],
        "viaCount": kinds["via"],
        "endpointsScope": "object_page",
        "endpoints": endpoints,
        "geometricInference": {
            "method": "exact_trace_end_coincidence_on_same_layer",
            "branchPointCount": sum(count >= 3 for count in incidences.values()),
            "limitations": ["trace interiors, via layer transitions and copper areas are excluded",
                            "coincidence does not establish native connectivity or electrical fan-out"],
        },
    }


def _svg_object(obj):
    kind = obj.get("kind")
    if kind == "trace" and (points := _trace_points(obj)):
        (x1, y1), (x2, y2) = points
        width = _numbers((obj.get("width"),), 1)
        stroke = f'stroke-width="{width[0]}"' if width and width[0] > 0 else 'vector-effect="non-scaling-stroke"'
        return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
                f'stroke="#cf673c" {stroke} stroke-linecap="round"/>')
    if kind in ("via", "hole"):
        circle = _numbers((obj.get("x"), obj.get("y"), obj.get("diameter")), 3)
        if circle and circle[2] > 0:
            x, y, diameter = circle
            return f'<circle cx="{x}" cy="{y}" r="{diameter / 2}" fill="#4b8bba"/>'
    box = _box(obj.get("bbox"))
    if box:
        xmin, ymin, xmax, ymax = box
        width, height = xmax - xmin, ymax - ymin
        if math.isfinite(width) and math.isfinite(height):
            fill = "#c28d35" if kind == "pad" else "none"
            radius = ''
            if kind == 'outline' and obj.get('paths'):
                path = obj['paths'][0]
                if len(path) == 7 and path[0] == 'R' and path[6]:
                    radius = f'rx="{float(path[6])}" '
            return (f'<rect x="{xmin}" y="{ymin}" width="{width}" height="{height}" {radius}'
                    f'fill="{fill}" stroke="#607682" stroke-dasharray="3 2" '
                    'vector-effect="non-scaling-stroke"/>')
    return ""


def _svg(page, bounds, y_up):
    xmin, ymin, xmax, ymax = bounds or (0, 0, 1, 1)
    width, height = xmax - xmin, ymax - ymin
    if not math.isfinite(width) or not math.isfinite(height):
        raise ValueError("SVG bounds must have finite width and height")
    if width == 0:
        xmin -= 0.5
        width = 1
    svg_y = -ymax if y_up else ymin
    if height == 0:
        svg_y -= 0.5
        height = 1
    transform = ' transform="scale(1 -1)"' if y_up else ""
    geometry = "".join(map(_svg_object, page))
    # Only static markup and validated finite numbers reach the SVG.
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{xmin} {svg_y} {width} {height}" '
            f'overflow="hidden"><g{transform}>{geometry}</g></svg>')


def query(snapshot: dict, *, region=None, net="", kind="", object_id="",
          offset=0, limit=100, include_svg=False) -> dict:
    """Query by exact identifiers and inclusive PCB bounding-box overlap in mil."""
    if region is not None and (region := _box(region)) is None:
        raise ValueError("region must be [xmin, ymin, xmax, ymax] in mil with finite ordered bounds")
    if any(not isinstance(value, str) for value in (net, kind, object_id)):
        raise ValueError("net, kind and object_id must be strings")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"offset must be a nonnegative integer and limit an integer from 1 to {MAX_LIMIT}")
    if type(include_svg) is not bool:
        raise ValueError("include_svg must be a boolean")

    objects = snapshot["objects"]
    net_objects = [obj for obj in objects if obj.get("net") == net] if net else objects
    matches = []
    unlocated_count = 0
    for obj in net_objects:
        if kind and obj.get("kind") != kind or object_id and obj.get("id") != object_id:
            continue
        if region is not None:
            box = _box(obj.get("bbox"))
            if box is None:
                unlocated_count += 1
                continue
            if not _overlaps(box, region):
                continue
        matches.append(obj)
    matches.sort(key=lambda obj: (str(obj.get("kind", "")), str(obj.get("id", ""))))
    page = matches[offset:offset + limit]
    coordinates = snapshot.get("coordinates", {"xAxis": "right", "yAxis": "up"})
    result = {
        "units": snapshot.get("units", "mil"),
        "coordinates": coordinates,
        "pcbId": snapshot.get("pcbId"),
        "pcbSha256": snapshot.get("pcbSha256"),
        "region": list(region) if region is not None else None,
        "regionMatch": "inclusive_bounding_box_overlap" if region is not None else None,
        "unlocatedCount": unlocated_count,
        "objects": page,
        "total": len(matches),
        "offset": offset,
        "limit": limit,
        "next_offset": offset + limit if offset + limit < len(matches) else None,
    }
    if region is not None:
        result['regionTraces'] = dict(
            scope='saved_page_round_ended_straight_tracks',
            items=[dict(id=o['id'], layer=o.get('layer'), **_track_window(o, region))
                   for o in page if o['kind']=='trace'])
    if net:
        result["net_topology"] = _net_topology(net, net_objects, page)
    if include_svg:
        bounds = region if region is not None else _bounds(matches)
        y_up = coordinates.get("yAxis", "up") == "up"
        result["svg"] = _svg(page, bounds, y_up)
        result["svgGeometry"] = {"scope": "object_page", "dashedShapes": "object_bounding_boxes",
                                 "boardYToSvgY": -1 if y_up else 1}
    return result


def _track_window(trace, bounds):
    """Closed XY window against a segment swept by a disk. Preserve box-only hits."""
    from shapely.geometry import LineString, Point, box
    points = _trace_points(trace)
    width = _numbers([trace.get('width')], 1)
    if not points or not width or width[0] <= 0:
        return dict(relation='unknown')
    x,y,u,v = bounds
    if x == u and y == v:
        window = Point(x,y)
    elif x == u or y == v:
        window = LineString([(x,y),(u,v)])
    else:
        window = box(*bounds)
    line = Point(points[0]) if points[0]==points[1] else LineString(points)
    radius = width[0]/2
    margins = [min(px-x,u-px,py-y,v-py) for px,py in points]
    gap = window.distance(line)-radius
    # Round-off at a common boundary can change sign in native mil.
    eps = 8*math.ulp(max(1., radius, *map(abs,bounds), *map(abs,points[0]+points[1])))
    relation = ('contained' if min(margins)>=radius-eps else
                'box_only' if gap>eps else 'tangent' if abs(gap)<=eps else 'overlap')
    return dict(relation=relation, gapMil=gap, endpointMarginsMil=margins)


def trace_regions(snapshot, trace):
    """Saved rectangular coverage for one requested track. Do not resolve precedence."""
    selectors = {}
    for row in snapshot.get('ruleSelectors', []):
        key = row.get('ruleSelect')
        if (isinstance(key, list) and len(key)==2 and key[0] in ('NET','REGION')
                and isinstance(key[1], str)):
            selectors.setdefault(tuple(key), []).append((row.get('ruleKeyValue') or {}).get('TRACK'))
    radius = trace['width']/2
    entries = []
    unknown = 0
    for region in snapshot['objects']:
        if region['kind']!='constraint':
            continue
        paths = region.get('paths')
        path = paths[0] if isinstance(paths,list) and len(paths)==1 else None
        if not (isinstance(path,list) and len(path)==7 and path[0]=='R'
                and _numbers(path[1:],6) and path[-2:]==[0,0] and path[3]>0 and path[4]>0):
            unknown += 1
            continue
        _,x,y,w,h,_,_ = path
        bounds = (x,y-h,x+w,y)
        if _box(region.get('bbox')) != bounds:
            unknown += 1
            continue
        evidence = _track_window(trace, bounds)
        if evidence['relation']=='unknown':
            unknown += 1
            continue
        if evidence['gapMil']>0:
            continue
        margins = evidence['endpointMarginsMil']
        layer = region.get('layer')
        entries.append(dict(id=region['id'], layer=layer,
                            sameLayer=layer==trace['layer'] if layer is not None else None,
                            regionType=region.get('regionType'),
                            trackBindings=selectors.get(('REGION',region['id']),[]),
                            endpointMarginsMil=margins, centersCovered=min(margins)>=0,
                            fullCopperCovered=min(margins)>=radius))
    return dict(traceId=trace['id'],netTrackBindings=selectors.get(('NET',trace.get('net')),[]),
                rectangles=entries[:100], omittedCount=max(0,len(entries)-100),
                unsupportedCount=unknown,effectiveTrackRule='unknown',
                limits='Saved XY rectangles intersecting round-ended track copper on any layer. '
                       'Signed endpoint margins use the closest supporting edge, negative outside. '
                       'Order does not establish priority. No DRC verdict.')
