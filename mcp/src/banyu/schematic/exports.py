"""Cross-check native BOM and both netlists against saved physical pads."""
import csv
from io import StringIO
from math import hypot, isfinite

from ..core.values import MIL_MM as MIL, require
from ..verification.reports import _load


def bill(path):
    raw = path.read_bytes()
    text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
    require(text.strip(), 'BOM 为空')
    table = csv.DictReader(StringIO(text, newline=''), delimiter='\t' if '\t' in text.splitlines()[0] else ',')
    fields = ('Manufacturer', 'Manufacturer Part', 'Supplier Part', 'Footprint', 'Value')
    headers = table.fieldnames or []
    require(len(headers) == len(set(headers)) and {'Designator', 'Quantity', *fields} <= set(headers),
            'BOM 列缺失或重复')
    parts = {}
    for row in table:
        require(None not in row and None not in row.values() and row['Footprint'].strip(), 'BOM 行不完整')
        refs = [ref.strip() for ref in row['Designator'].split(',')]
        require(row['Quantity'].strip().isdecimal() and len(refs) == int(row['Quantity']), 'BOM 数量不一致')
        for ref in refs:
            require(ref and ref not in parts, 'BOM 位号为空或重复')
            parts[ref] = {k: row[k] for k in fields}
    require(parts, 'BOM 缺少器件')
    return parts


def verify_pads(board, actual):
    if board.parts.keys() != actual.keys():
        raise ValueError('编辑器位号集合改变')
    count, worst = 0, 0.
    for ref, part in board.parts.items():
        row = actual[ref]
        require(all(isfinite(row[k]) for k in ('x', 'y', 'a')) and
                all(isfinite(x) and isfinite(y) for _, _, x, y, *_ in row['pads']),
                '编辑器坐标或角度无效 ' + ref)
        if (row['id'] != part['id'] or hypot(row['x']*MIL-part['xMm'], -row['y']*MIL-part['yMm']) > .00001
                or abs((row['a']-part['angle']+180) % 360-180) > .00001):
            raise ValueError('编辑器器件身份或位置不符 ' + ref)
        # The editor rounds pin coordinates to 0.1 mil. Consume each physical pad once.
        remaining = list(row['pads'])
        for pin, net, _, shape in board.pads(part):
            point = shape.centroid
            distance, index = min(((hypot(x*MIL-point.x, -y*MIL-point.y), i)
                                   for i, (n, signal, x, y, *_) in enumerate(remaining)
                                   if (str(n), signal) == (pin, net)), default=(float('inf'), None))
            if not isfinite(distance) or distance > .002:
                raise ValueError(f'编辑器焊盘中心或网络不符 {ref}.{pin}')
            remaining.pop(index)
            worst = max(worst, distance)
            count += 1
        if remaining:
            raise ValueError('编辑器出现额外焊盘 ' + ref)
    return dict(components=len(actual), pads=count, maxPadErrorMm=round(worst, 6))


def _component_map(data, *, bill_rows=None):
    parts = {}
    for item in data['components'].values():
        props = item['props']
        ref = props['Designator']
        require(isinstance(ref, str) and ref.strip() and ref not in parts, '导出网表位号为空或重复')
        require(isinstance(props.get('FootprintName'), str) and props['FootprintName'].strip()
                and isinstance(props.get('Manufacturer Part'), str), '导出网表封装或料号未解析 ' + ref)
        if bill_rows is not None:
            require(ref in bill_rows, 'BOM 缺少位号 ' + ref)
            for field in ('Value', 'Manufacturer'):
                if field in props:
                    require(props[field] == bill_rows[ref][field], '网表与 BOM 属性不符 ' + ref + ' ' + field)
        pins = {}
        for key, row in item['pinInfoMap'].items():
            require(type(key) in (int, str) and str(key) not in pins,
                    '导出网表脚号为空值或重复 ' + ref)
            require(isinstance(row['net'], str), '引脚网络缺失 ' + ref)
            require(str(key).strip() or (key == '' and not row['net']), '导出网表脚号未解析 ' + ref)
            pins[str(key)] = row['net']
        if pins.get('') == '':
            del pins['']  # An unnumbered, netless mechanical tab has no schematic terminal.
        parts[ref] = dict(mpn=props['Manufacturer Part'], code=props.get('Supplier Part') or '',
                          footprint=props['FootprintName'], pins=pins)
    return parts


def compare_exports(folder, report, board, *, check_properties=False):
    """Check every exported terminal, including repeated physical pad numbers."""
    parts = bill(folder / 'BOM.csv')
    expected = parts if check_properties else None
    sch = _component_map(_load(folder / 'sch.json'), bill_rows=expected)
    pcb = _component_map(_load(folder / 'pcb.json'), bill_rows=expected)
    require(sch == pcb and sch.keys() == parts.keys() == board.parts.keys(),
            '原理图、PCB 逐脚网表或 BOM 位号不一致')
    checks = verify_pads(board, report['all'])
    for ref, row in sch.items():
        item = parts[ref]
        require((row['mpn'], row['code'], row['footprint']) ==
                (item['Manufacturer Part'], item['Supplier Part'], item['Footprint']),
                'BOM 料号或封装不一致 ' + ref)
        observed = report['all'][ref]
        require(row['footprint'] == observed['footprint'] and row['code'] == (observed.get('code') or ''),
                '原生器件封装或料号不一致 ' + ref)
        pads = [p for p in board.pads(board.parts[ref]) if p[0] or p[1]]
        require(set(row['pins']) == {no for no, *_ in pads} and
                all(row['pins'][no] == net for no, net, *_ in pads),
                '保存的 PCB 脚号或网络不一致 ' + ref)
    checks.update(bom=len(parts), logicalPins=sum(len(row['pins']) for row in sch.values()),
                  netlistMatch=True, bomMatch=True,
                  missingSupplierCodes=sum(not r['code'] for r in sch.values()))
    return checks, (sch, parts)
