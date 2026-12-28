"""Match explicit reference rows to saved values, never to agent-supplied measurements."""
from collections import defaultdict
from decimal import Decimal
import re


RESISTOR = re.compile(r'(R[0-9]{1,6})\s*[:：=,，\t]\s*(.*)')
OHMS = re.compile(r'([0-9]{1,8}(?:\.[0-9]{1,6})?)\s*([kK]?)\s*(?:Ω|Ω|(?i:ohms?))')


def ohms(text):
    match = OHMS.fullmatch(text.strip()) if isinstance(text, str) else None
    if match:
        return float(Decimal(match[1]) * (1000 if match[2] else 1))
    return None


def resistors(objects):
    attributes = defaultdict(lambda: defaultdict(list))
    for (kind, key), row in objects.items():
        if kind == 'ATTR' and row.get('key') in ('Designator', 'Value'):
            parent = row.get('parentId')
            if parent and ('COMPONENT', parent) in objects:
                attributes[parent][row['key']].append((key, row.get('value')))
    found = defaultdict(list)
    for fields in attributes.values():
        names, values = fields['Designator'], fields['Value']
        for _, name in names:
            if isinstance(name, str) and re.fullmatch(r'R[0-9]{1,6}', name):
                found[name].append(values[0] if len(names) == len(values) == 1 else (None, None))
    return {name: entries[0] for name, entries in found.items() if len(entries) == 1}


def compare_parameters(board, source, objects, start=1):
    if source['status'] != 'available':
        return dict(status=source['status'], checked=0, message=source['message'], sourceAuthenticated=False)
    left, bottom, right, top = board.edge.bounds
    size = [round(right - left, 9), round(top - bottom, 9)]
    actual = {'sizeMm': size, 'maxSizeMm': size, 'maxWidthMm': size[0], 'maxHeightMm': size[1]}
    saved = resistors(objects)
    rows = []
    for entry in source['entries']:
        row = dict(line=entry['line'], status='unverified')
        if entry['truncated'] or source['method'] == 'ocr':
            rows.append(row)
            continue
        resistor = RESISTOR.fullmatch(entry['quote'])
        if resistor:
            ref, text = resistor.groups()
            attr, label = saved.get(ref, (None, None))
            stated, design = ohms(text), ohms(label)
            row.update(field='schematicResistanceOhm', ref=ref)
            if attr and design is not None and stated is not None:
                row.update(status='matches' if design == stated else 'conflict',
                           stated=stated, saved=design, valueAttrId=attr)
            rows.append(row)
            continue
        value = entry['constraint']
        field = value and value['field']
        if field not in actual:
            if entry['pending']:
                rows.append(row)
            continue
        if field == 'maxSizeMm':
            match = all(a <= b for a, b in zip(size, value['value'], strict=True))
        elif field == 'sizeMm':
            match = size == value['value']
        else:
            match = actual[field] <= value['value']
        row.update(status='matches' if match else 'conflict', field=field,
                   stated=value['value'], measured=actual[field])
        rows.append(row)
    checked = sum(row['status'] != 'unverified' for row in rows)
    status = 'compared' if checked else 'unverified'
    if checked and (checked < len(rows) or start > 1 or source['nextStart'] or source.get('pages', 1) != 1):
        status = 'partial'
    if any(row['status'] == 'conflict' for row in rows):
        status = 'conflict'
    citation = {key: source[key] for key in ('path', 'sha256', 'page', 'method', 'nextStart')}
    citation.update(start=start, pages=source.get('pages'))
    return dict(status=status, checked=checked, rows=rows, sizeMm=size, source=citation,
                sourceAuthenticated=False,
                scope='仅本次最多 40 行中的板框尺寸和明确位号的原理图标称阻值。未认证资料来源、完整性、器件选型或实物。')
