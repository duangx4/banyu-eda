"""Compare nominal, same-net copper contacts. Never infer electrical continuity."""
from collections import Counter
from shapely.geometry import Point, LineString, box
from shapely.affinity import rotate
from shapely.ops import nearest_points


def geometry(o, parts, layers):
    """Centre geometry plus radius, or an outer bound if exact shape is unavailable."""
    kind, layer = o['kind'], o.get('layer')
    active = {layer} if layer in layers else None
    if kind == 'trace' and (o.get('width') or 0) > 0:
        return active, LineString([o['start'], o['end']]), o['width']/2, True
    if kind == 'via' and o.get('viaType') == 'NORMAL' and (o.get('diameter') or 0) > 0:
        return layers, Point(o['x'], o['y']), o['diameter']/2, True
    if kind == 'pad':
        if layer == 12:
            active = layers
        shape = o.get('shape') or {}
        w, h = (shape.get('width') or 0)/2, (shape.get('height') or 0)/2
        part = parts.get(o.get('parentId'), {})
        if min(w,h) > 0 and shape.get('padType') in ('RECT','OVAL','ELLIPSE'):
            x,y = o['x'],o['y']
            if shape['padType'] == 'ELLIPSE' and w == h:
                return active, Point(x,y), w, True
            if (shape['padType'] != 'ELLIPSE' and part.get('angle') is not None
                    and o.get('angle') is not None and part.get('layer') in (1,2)):
                angle = part['angle'] + (-1 if part['layer']==2 else 1)*o['angle']
                percent = 100 if shape['padType']=='OVAL' else shape.get('radius',0)
                if isinstance(percent,(int,float)) and 0 <= percent <= 100:
                    r = min(w,h)*percent/100
                    a,b = w-r,h-r
                    if min(a,b)>0:
                        core = box(x-a,y-b,x+a,y+b)
                    elif max(a,b)>0:
                        core = LineString([(x-a,y-b),(x+a,y+b)])
                    else:
                        core = Point(x,y)
                    return active, rotate(core,angle,origin=(x,y)), r, True
    return active, box(*o['bbox']) if o.get('bbox') else None, 0, False


def measure(left, right):
    la,g,r,exact = left
    lb,h,s,known = right
    if la and lb and not la & lb:
        return dict(state='clear',basis='different_layers')
    if g is None or h is None:
        return dict(state='unknown',basis='missing_geometry')
    gap = g.distance(h)-r-s
    state = 'clear' if gap>1e-8 else 'unknown'
    if exact and known and la and lb:
        # Distance between two unbuffered polygons is zero even for interior overlap.
        if gap < -1e-8 or (r == s == 0 and gap == 0 and g.intersection(h).area > 1e-8):
            state = 'touch'
    return dict(state=state, basis='nominal' if exact and known else 'outer_bound',
                layers=sorted(la & lb) if la and lb else None, gapMil=gap,
                nearestCoreMil=[list(p.coords[0]) for p in nearest_points(g,h)])


def changes(data, projected, *, old=None, candidates=()):
    result = []
    for row in iter_changes(data, projected, old=old, candidates=candidates):
        if len(result) >= 512:
            raise ValueError('contact report too large')
        result.append(row)
    return result


def iter_changes(data, projected, *, old=None, candidates=()):
    """Compare against the original snapshot even for a simultaneous displacement."""
    rows = data['objects']
    layers = set(data.get('copperLayers') or [1,2])
    parts = {o['id']:o for o in rows if o['kind']=='component'}
    moved = {o['id']:o for o in projected['objects'] if o['kind']=='component'}
    counts = Counter(o.get('id') for o in rows)
    exclude = {o['id'] for o in old or ()}
    pairs = [(a,b) for a,b in zip(rows,projected['objects'],strict=True)
             if a['kind'] in ('trace','pad','via','arc') and a.get('id') not in exclude]
    def geom(o, poses=parts):
        return geometry(o,poses,layers)
    groups = []
    if old:
        net = old[0]['net']
        groups.append((None, net, [(o['id'],geom(o)) for o in old],
                       [(key,(active,g,r,True)) for key,n,active,g,r in candidates if n==net]))
    else:
        additions = {}
        for key, net, active, g, r in candidates:
            additions.setdefault(net, []).append((key, (active, g, r, True)))
        groups.extend((None, net, [], items) for net, items in additions.items())
        for a,b in pairs:
            if a is not b and a['kind']=='pad':
                groups.append((a['id'],a.get('net'),[(a['id'],geom(a))],[(b['id'],geom(b,moved))]))
    if sum(len(x)+len(y) for _,_,x,y in groups)*len(pairs)>4_000_000:
        raise ValueError('contact comparison budget exceeded')
    for pad,net,before,after in groups:
        for a,b in pairs:
            key = a.get('id')
            if (pad and key==pad) or (net and a.get('net') and net!=a['net']):
                continue
            def check(items,other,poses):
                shape = geom(other,poses)
                hits = []
                for name,source in items:
                    hit = measure(source,shape)
                    if hit['state']!='clear':
                        hits.append(dict(source=name,**hit))
                return hits
            pre,post = check(before,a,parts),check(after,b,moved)
            if not (pre or post):
                continue
            uncertain = not net or not a.get('net') or not key or counts[key]!=1 or (pad and counts[pad]!=1)
            if uncertain or any(hits and not any(h['state']=='touch' for h in hits)
                                for hits in (pre,post)):
                state = 'unknown'
            elif pre and post:
                state = 'retained'
            else:
                state = 'lost' if pre else 'added'
            yield dict(pad=pad, net=net, objectId=key, kind=a['kind'], change=state,
                       identityKnown=not bool(uncertain), before=pre, after=post)
