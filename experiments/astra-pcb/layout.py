"""Geometry, placement checks and deterministic local refinement. No EDA dependency."""
import itertools
import json
import math

from task import EVIDENCE, read

TASK = read(EVIDENCE / 'task.json')
FIXED = TASK['fixed']
MOVABLE = sorted(TASK['parts'].keys() - FIXED.keys())
PAIRS = [('U1.4','C1.1'), ('U1.3','C2.1'), ('U2.8','C5.1'), ('U3.5','C7.1')]


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate reference')
    return result


def parse(text):
    result = json.loads(text, object_pairs_hook=unique)
    if not isinstance(result, dict) or sorted(result) != MOVABLE:
        raise ValueError('expected exactly the movable references')
    for ref, point in result.items():
        if (not isinstance(point, list) or len(point) != 3 or
                not all(type(n) in (float, int) and math.isfinite(n) for n in point)
                or point[2] not in (0, 90, 180, 270)):
            raise ValueError(f'invalid placement: {ref}')
    return result


def transform(pos, dx, dy):
    x,y,a = pos
    u,v = [(dx,dy), (dy,-dx), (-dx,-dy), (-dy,dx)][int(a//90)]
    return x+u, y+v


def box(ref, pos):
    x,y,u,v = TASK['parts'][ref]['courtyard']
    a,b = transform(pos,x,y)
    c,d = transform(pos,u,v)
    return min(a,c), min(b,d), max(a,c), max(b,d)


def overlap(a,b,gap=0):
    return min(a[2]-b[0],b[2]-a[0],a[3]-b[1],b[3]-a[1]) + gap > 1e-8


def inside(rect):
    # Convex clockwise outline in screen coordinates, including corner chamfers.
    points = TASK['outline']
    return all((c-a)*(y-b) >= (d-b)*(x-a)-1e-8
               for (a,b),(c,d) in zip(points,points[1:]+points[:1])
               for x,y in itertools.product(rect[::2],rect[1::2]))


def issues(placement):
    boxes = {r:box(r,p) for r,p in (FIXED | placement).items()}
    return ([f'outside: {r}' for r in MOVABLE if not inside(boxes[r])] +
            [f'overlap: {a} {b}' for a,b in itertools.combinations(boxes,2)
             if overlap(boxes[a],boxes[b])])


def metrics(placement):
    pads, nets = {}, {}
    for r,p in (FIXED | placement).items():
        for pin,net,x,y,*_ in TASK['parts'][r]['pads']:
            if net:
                spot = transform(p,x,y)
                pads[r+'.'+pin] = spot
                nets.setdefault(net,[]).append(spot)
    distances = {a+'-'+b:round(math.dist(pads[a], pads[b]),4) for a,b in PAIRS}
    spans = {n:sum(max(axis)-min(axis) for axis in zip(*pts)) for n,pts in nets.items()}
    return dict(pin_mm=distances, max_pin_mm=max(distances.values()), hpwl_mm=round(sum(spans.values()),4))


def refine(placement):
    # Small bounded search. Preserve the proposed functional zones and rotations.
    result = placement.copy()
    for step in (0.5, 0.5, 0.25):
        for ref in MOVABLE:
            x,y,a = result[ref]
            obstacles = [box(r,p) for r,p in (FIXED | result).items() if r != ref]
            best = None
            for dx,dy in itertools.product((0,-step,step), repeat=2):
                point = [round(x+dx,4),round(y+dy,4),a]
                rect = box(ref,point)
                if not inside(rect) or any(overlap(rect,b,0.25) for b in obstacles):
                    continue
                m = metrics(result | {ref:point})
                score = m['hpwl_mm'] + 2*sum(m['pin_mm'].values()) + 3*m['max_pin_mm']
                if best is None or score < best[0]:
                    best = score,point
            if best is not None:
                result[ref] = best[1]
    return result
