"""Read-only, whole-board evidence. No electrical or design verdicts."""
from collections import defaultdict
from math import dist
from datetime import datetime, timezone


def review_facts(snapshot, report, *, offset=0, limit=100):
    groups = defaultdict(list)
    for item in snapshot['objects']:
        if item.get('net') and item['kind'] in {'trace','via','pad','poured','copper'}:
            groups[item['net']].append(item)
    rows = []
    for name, objects in sorted(groups.items()):
        pads = sorted((o for o in objects if o['kind']=='pad'), key=lambda o:o['id'])
        traces = [o for o in objects if o['kind']=='trace']
        widths = sorted({t['width'] for t in traces})
        by_layer = defaultdict(float)
        for t in traces:
            by_layer[str(t['layer'])] += dist(t['start'],t['end'])
        pours = [o for o in objects if o.get('primitiveType')=='POUR']
        caches = [o for o in objects if o['kind']=='poured']
        rows.append(dict(net=name, padCount=len(pads), padIds=[p['id'] for p in pads[:16]],
                         traceCount=len(traces), widthRangeMil=[widths[0],widths[-1]] if widths else None,
                         traceLengthMil={k:round(v,5) for k,v in sorted(by_layer.items())},
                         viaCount=sum(o['kind']=='via' for o in objects),
                         pourIds=sorted(p['id'] for p in pours),
                         savedFillFlags=sum(o['filledPolygonCount'] for o in caches)))
    return dict(scope='whole_board', source='saved_objects_and_planar_geometry',
                observedAt=datetime.now(timezone.utc).isoformat(), reportStatus=report.get('status','unknown'),
                nets=rows[offset:offset+limit], total=len(rows), offset=offset,
                nextOffset=offset+limit if offset+limit<len(rows) else None,
                unknown=['assembly envelope','operating conditions','reference plane continuity',
                         'copper fill freshness','actual current path','physical validation'],
                method='Sum of planar line segment lengths per layer. Vias and pours excluded. '
                       'First 16 pad IDs per net. No continuity, delay or impedance inference.')
