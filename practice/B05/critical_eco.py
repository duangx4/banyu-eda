"""Execute one measured ECO in an isolated X1 copy and audit the saved primitives."""
from collections import Counter
import json
from math import gcd

import buck_loop
import can_pair
import crystal_loop
from c22 import drills, geometry
from critical_paths import report, rounded
from paste_via import scan
from power_bypass import pad_map
from release import checks
from revb import accept
from sdio import check_delta, metrics as sdio_metrics
from simulation import bom
from verify import active, require
from x1 import NAME, OUT, PCB, action, load, save

MODULES = {'can': can_pair, 'buck': buck_loop, 'crystal': crystal_loop}


def legend(art, ref, position):
    # art.py draws independent 1.8 x 0.8 mm R/C rectangles and centred labels on layer 9.
    label, = [d for k, d in art if k == 'STRING' and d['text'] == ref]
    previous, = [d['path'] for k, d in art if k == 'POLY' and len(d['path']) == 11
                 and abs((d['path'][0] + d['path'][5]) / 2 - label['x']) < .001
                 and abs((d['path'][1] + d['path'][6]) / 2 - label['y']) < .001]
    x, y, angle = position
    vertical = angle % 180 == 90
    w, h = (.4, .9) if vertical else (.9, .4)
    l, r, t, b = [round(v / .0254, 4) for v in (x-w, x+w, -y+h, -y-h)]
    return dict(x=round(x / .0254, 4), y=round(-y / .0254, 4), angle=90 if vertical else 0,
                path=[l, t, 'L', r, t, r, b, l, b, l, t], previous=previous)


def preview(operation):
    module = MODULES[operation]
    current = report()
    signals = rounded(sdio_metrics(current))
    require(not signals['outliers'] and not signals['d3Loop'] and signals['dataVias'] == [2]*4,
            'expected an accepted SDIO candidate')
    parts = load(OUT / 'final.json')['all']
    art = [(k, d) for k, d in active(PCB, 'PCB') if d.get('layerId') == 9]
    marks = dict(module.MOVES)
    if operation == 'buck':
        marks.update(C1=(18.8, 2, 90), C2=(19.55, 7.55, 270))
    return dict(before=rounded(module.metrics(current)), sdio=signals,
                remove=module.REMOVE, add=module.ADD, oldVias=module.OLD_VIAS, newVias=module.NEW_VIAS,
                moves=module.MOVES, padNets={r: pad_map(parts[r]) for r in module.MOVES},
                legend={r: legend(art, r, p) for r, p in marks.items()})


def update_assembly(payload, marks):
    # The editor returned an unrelated rectangle for R29. Bind the original art.py
    # records on the unopened copy by layer, label and exact source outline.
    lines = payload.splitlines(keepends=True)
    found = Counter()
    pcb = False
    for index, line in enumerate(lines):
        header, body = line.split(b'||', 1)
        kind = json.loads(header)['type']
        raw = body.rstrip(b'|\r\n')
        if kind == 'DOCHEAD':
            pcb = json.loads(raw)['docType'] == 'PCB'
        if not pcb or kind not in ('STRING', 'POLY') or not raw:
            continue
        row = json.loads(raw)
        if row['layerId'] != 9:
            continue
        for ref, mark in marks.items():
            if kind == 'STRING' and row['text'] == ref:
                row.update({k: mark[k] for k in ('x', 'y', 'angle')})
            elif kind == 'POLY' and row['path'] == mark['previous']:
                row['path'] = mark['path']
            else:
                continue
            found[ref, kind] += 1
            lines[index] = header + b'||' + json.dumps(row, separators=(',', ':')).encode() + body[len(raw):]
            break
    require(found == Counter((r, k) for r in marks for k in ('STRING', 'POLY')), 'ambiguous assembly record')
    return b''.join(lines)


def check_parts(base, moves):
    require(bom(base) == bom(OUT), 'BOM changed')
    old, new = [load(p / 'final.json')['all'] for p in (base, OUT)]
    a, b = [load(p / 'board.json') for p in (base, OUT)]
    require(old.keys() == new.keys() == a.keys() == b.keys(), 'component set')
    for ref in old:
        if ref not in moves:
            require(old[ref] == new[ref] and a[ref] == b[ref], 'unexpected movement: ' + ref)
            continue
        x, y, angle = moves[ref]
        part = b[ref]
        require(abs(part['x']*.0254 - x) < .01 and abs(part['y']*.0254 + y) < .01 and
                part['a'] % 360 == angle and pad_map(old[ref]) == pad_map(new[ref]) and
                all(a[ref][k] == part[k] for k in ('id', 'model', 'footprint', 'code')), 'part: ' + ref)
    return {a[r]['id'] for r in moves}


def line_coverage(lines):
    # Signed endpoints preserve multiplicity. Only adjoining collinear intervals
    # with identical net, layer and width cancel at an editor-inserted split.
    endpoints = Counter()
    for net, layer, x, y, u, v, width in lines:
        p, q = sorted((round(a * 100000), round(b * 100000)) for a, b in ((x, y), (u, v)))
        dx, dy = q[0] - p[0], q[1] - p[1]
        div = gcd(dx, dy)
        require(div != 0, 'zero-length segment')
        key = net, layer, width, dx // div, dy // div
        endpoints[key, p] += 1
        endpoints[key, q] -= 1
    return endpoints


def check_geometry(base, changes, ids):
    old, new = geometry(base / NAME / 'pcb/PCB1.epcb2'), geometry(PCB)
    def filtered(diff, added):
        copper, rest = Counter(), Counter()
        for kind, raw in diff.elements():
            if kind in ('LINE', 'VIA'):
                copper[kind, raw] += 1
                continue
            row = json.loads(raw)
            if kind == 'COMPONENT' or (kind == 'ATTR' and row['parentId'] in ids):
                for name in ('x', 'y', 'angle'):
                    row.pop(name, None)
            elif kind == 'STRING' and row['layerId'] == 9:
                mark = changes['legend'][row['text']]
                for name in ('x', 'y', 'angle'):
                    value = row.pop(name)
                    if added:
                        require(abs(value - mark[name]) < .001, 'assembly text ' + name)
            elif kind == 'POLY' and row['layerId'] == 9:
                path = row.pop('path')
                require(path in [v['path' if added else 'previous'] for v in changes['legend'].values()],
                        'assembly outline mismatch')
            else:
                raise ValueError('unexpected primitive diff: ' + kind)
            rest[kind, json.dumps(row, sort_keys=True)] += 1
        count = check_delta(copper, changes['add' if added else 'remove'],
                            map(tuple, changes['newVias' if added else 'oldVias']), line_signature=line_coverage)
        return rest, count
    removed, old_count = filtered(old - new, False)
    added, new_count = filtered(new - old, True)
    require(removed == added, 'unapproved attributes changed')
    art = [(k, d) for k, d in active(PCB, 'PCB') if d.get('layerId') == 9]
    for ref, mark in changes['legend'].items():
        row, = [d for k, d in art if k == 'STRING' and d['text'] == ref]
        require(all(abs(row[k] - mark[k]) < .001 for k in ('x', 'y', 'angle')) and
                sum(k == 'POLY' and d['path'] == mark['path'] for k, d in art) == 1, 'assembly ' + ref)
    old_holes, new_holes = drills(base), drills(OUT)
    for key, delta in [('oldVias', old_holes - new_holes), ('newVias', new_holes - old_holes)]:
        require(delta == Counter((x, y, .30) for _, x, y in changes[key]), 'Gerber drill delta')
    return old_count, new_count


def apply(base, job):
    op, changes = job['operation'], job['changes']
    module = MODULES[op]
    require(OUT.name.startswith(f"X1-C-{job['outputRevision'][-1]}-{op}-omp-"), 'unexpected candidate')
    PCB.write_bytes(update_assembly(PCB.read_bytes(), changes['legend']))
    args = {k: changes[k] for k in ('remove', 'add', 'oldVias', 'newVias', 'moves', 'padNets')}
    result = action('routeCritical', copyOnly=True, operation=op, **args)
    require(result['errors'] == [], 'strict DRC after ' + op)
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)
    checks()
    accept()
    ids = check_parts(base, module.MOVES)
    removed, added = check_geometry(base, changes, ids)
    require(not scan(OUT / 'Gerber.zip')['hits'], 'paste/drill overlap')
    current = report()
    sdio = rounded(sdio_metrics(current))
    require(sdio == {**changes['sdio'], 'totalVias': current['vias']}, 'SDIO changed')
    after = rounded(module.metrics(current))
    module.validate(changes['before'], after)
    summary = dict(operation=op, revision=job['outputRevision'], baseline=job['revision'],
                   baselinePcbSha256=job['pcbSha256'], before=changes['before'], after=after,
                   sdio=sdio, moved=module.MOVES, assembly=list(changes['legend']),
                   removedLines=removed, addedLines=added,
                   pasteViaOverlaps=0, hardwareTested=False)
    save(OUT / 'critical-result.json', summary)
    return summary
