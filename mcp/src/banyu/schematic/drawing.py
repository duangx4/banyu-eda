"""Inventory page-level graphics without treating library graphics or wires as frames."""
from collections import Counter
import json

from ..core.values import require
from ..easyeda.board import split_record


def page_objects(data, sheet_id):
    active = False
    objects = {}
    for number, line in enumerate(data.decode('utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        head, body = split_record(line, number)
        meta = json.loads(head)
        require(isinstance(meta, dict), f'原理图第 {number} 行记录头无效')
        kind = meta['type']
        if kind == 'DOCHEAD':
            doc = json.loads(body)
            active = doc['docType'] == 'SCH_PAGE' and doc['uuid'] == sheet_id
            continue
        if not active or kind in ('META', 'CANVAS'):
            continue
        key = kind, meta.get('id')
        if not body:
            objects.pop(key, None)
            continue
        row = json.loads(body)
        require(isinstance(row, dict), f'原理图第 {number} 行图元无效')
        objects[key] = row
    return objects


def drawing_inventory(objects):
    wires = {i for kind, i in objects if kind == 'WIRE' and i}
    counts = Counter(kind for kind, _ in objects)
    wired = sum(kind == 'LINE' and row.get('lineGroup') in wires
                for (kind, _), row in objects.items())
    other = sum(n for kind, n in counts.items() if kind not in ('ATTR', 'COMPONENT', 'WIRE', 'TEXT', 'LINE'))
    other += counts['LINE'] - wired
    if not counts['COMPONENT']:
        status = 'insufficient_data'
    elif not other:
        status = 'no_separate_graphics'
    else:
        status = 'inspect_graphics'
    return dict(status=status, textRecords=counts['TEXT'], wireSegments=wired,
                otherRecords=other, rectangleRecords=counts['RECT'] + counts['RECTANGLE'],
                scope='仅统计图页独立记录，排除库内图形、器件、属性及已归属导线的线段。其他记录不一定是框。',
                nextAction='查看导出图，核对功能分框及标题、位号与符号遮挡；不从图元数量判定分区通过。')
