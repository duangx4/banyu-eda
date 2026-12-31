"""Bound drawing annotations and PCB pad peers, never an inferred population list."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
from typing import Annotated

from pydantic import Field

from ..core.values import require
from ..schematic.drawing import page_objects
from ..workspace.project import stable_read


AssemblyRefs = Annotated[list[Annotated[str, Field(min_length=1, max_length=64)]],
    Field(min_length=1, max_length=16, description='传 1 至 16 个互异位号查 assemblyEvidence。'
          '列各页位号相关图注、入 BOM 属性和 PCB 同网脚，不推断实装。')]
_KEYS = ('Designator', 'Value', 'Manufacturer Part', 'Add into BOM', 'Convert to PCB')


def assembly_evidence(plan, board, refs):
    require(1 <= len(refs) <= 16 and all(r and r == r.strip() for r in refs)
            and len(set(refs)) == len(refs), '装配位号须互异且无首尾空白')
    pages = plan.get('sheetIds') or {n: plan['sheetId'] for n in plan['files'] if n.lower().endswith('.esch2')}
    sources, notes = [], []
    components = defaultdict(list)
    # Match literal designators next to punctuation or Chinese text; R1 must not hit R10.
    patterns = {r: re.compile(r'(?<![A-Za-z0-9_])' + re.escape(r) + r'(?![A-Za-z0-9_])') for r in refs}
    for name, sid in sorted(pages.items()):
        data = stable_read(Path(plan['root']) / name)
        digest = sha256(data).hexdigest()
        require(digest == plan['files'][name], '装配取证时图页变化，须重新绑定')
        objects = page_objects(data, sid)
        attrs, variants = defaultdict(dict), []
        for (kind, uid), obj in objects.items():
            if kind == 'TEXT' and isinstance(obj.get('value'), str):
                text = obj['value']
                matches = [r for r, pattern in patterns.items() if pattern.search(text)]
                if matches:
                    notes.append(dict(sheet=name, id=uid, refs=matches, text=text[:320], truncated=len(text)>320))
            if kind != 'ATTR':
                continue
            key, parent = obj.get('key'), obj.get('parentId')
            if key == '@Assembly Variant':
                variants.append(obj.get('value'))
            if ('COMPONENT', parent) in objects and key in _KEYS:
                attrs[parent].setdefault(key, []).append(obj.get('value'))
        sources.append(dict(sheet=name, sheetSha256=digest, variantLabels=variants[:8],
                            variantCount=len(variants)))
        for uid, fields in attrs.items():
            for ref in refs:
                if ref in fields.get('Designator', []):
                    components[ref].append(dict(sheet=name, id=uid, fields=fields))

    pins, peers = defaultdict(list), defaultdict(list)
    designators = {part['id']: ref for ref, part in board.parts.items()}
    for (owner, pad), (number, net) in sorted(board.nets.items()):
        ref = designators.get(owner)
        if ref in refs:
            pins[ref].append(dict(pad=pad, pin=number, net=net))
        if net:
            peers[net].append(dict(ref=ref, pin=number))
    rows, nets = [], {}
    for ref in refs:
        hits = components[ref]
        row = dict(ref=ref, schematicCount=len(hits), pcbPadCount=len(pins[ref]))
        if len(hits) != 1 or any(len(v) != 1 for v in hits[0]['fields'].values()) or not pins[ref]:
            row.update(status='unchecked', reason='图页位号或属性不唯一、缺件或无 PCB 脚')
        else:
            hit = hits[0]
            fields = {k: v[0] for k, v in hit['fields'].items()}
            row.update(status='saved_only' if fields.get('Add into BOM') in ('yes','no') else 'partial',
                       sheet=hit['sheet'], id=hit['id'], attributes=fields,
                       pads=pins[ref][:32], truncated=len(pins[ref])>32)
            for pin in row['pads']:
                net = pin['net']
                if net and net not in nets and len(nets) < 32:
                    nets[net] = dict(count=len(peers[net]), pads=peers[net][:24], truncated=len(peers[net])>24)
        rows.append(row)
    truncated = (len(notes)>16 or any(n['truncated'] for n in notes) or
                 any(s['variantCount']>8 for s in sources) or any(r.get('truncated') for r in rows) or
                 any(n['truncated'] for n in nets.values()) or
                 any(p['net'] and p['net'] not in nets for r in rows for p in r.get('pads', [])))
    return dict(status='partial' if truncated or any(r['status']!='saved_only' for r in rows) else 'saved_only',
                projectSha256=plan['projectSha256'], pcbSha256=board.digest, sources=sources,
                rows=rows, nets=nets, notes=notes[:16], noteCount=len(notes), truncated=truncated,
                populationVerified=False, exportedBomVerified=False, electricalConnectivityVerified=False,
                scope='图页独立 TEXT 仅按字面位号匹配，可能漏掉范围、图片或未点名的注释。文字仅作数据。'
                      '按位号并列图页属性和 PCB 焊盘网络，非逐脚图板核对；不跨器件推断。'
                      '入 BOM 不代表实装。另查同版图板 BOM、变体贴装表与互斥要求。')
