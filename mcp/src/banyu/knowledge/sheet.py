"""Offline inventory of one saved EasyEDA .esch2, independent of PCB binding."""
import argparse
import hashlib
import json
from pathlib import Path

from shapely.geometry import Point, LineString

from .checks import drawing, UNKNOWN, FAIL
from .sheet_layout import inspect_layout


def docs(raw):
    sections = {}
    records = None
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        header, body = line.split("||", 1)
        head = json.loads(header)
        # EasyEDA may omit the final pipe, including on tombstones ending at ||.
        if not isinstance(head, dict):
            raise ValueError("记录头无效")
        kind, key = head["type"], head.get("id")
        data = body.removesuffix("|")
        row = json.loads(data) if data else None
        if kind == "DOCHEAD":
            records = sections.setdefault((row["docType"], row["uuid"]), {})
        elif records is None:
            raise ValueError("缺少文档头")
        elif row is not None and not isinstance(row, dict):
            raise ValueError("图元内容无效")
        elif row is not None:
            records[kind, key] = row
        else:
            records.pop((kind, key), None)
    return sections


def one(seq):
    item, = seq
    return item


def inspect_sheet(raw, required, bound_render=None):
    required = True if required is None else required
    sections = docs(raw)
    page = one(s for (t, _), s in sections.items() if t == "SCH_PAGE")
    wires = {key for t, key in page if t == "WIRE" and key}
    lines = []
    graphics = []
    for (kind, _), row in page.items():
        if kind == "LINE" and row.get("lineGroup") in wires:
            lines.append(LineString([(row["startX"], row["startY"]), (row["endX"], row["endY"])]))
        elif kind not in ("META", "CANVAS", "ATTR", "WIRE", "COMPONENT", "TEXT"):
            graphics.append(kind)
    components = {k: v for (t, k), v in page.items() if t == "COMPONENT"}
    layout = inspect_layout(page, sections, lines, required)
    report = drawing(required, bound_render if components else None, None)
    if layout['designators'] and not layout['unsupported']:
        report['missing'] = [v for v in report['missing'] if v!='图框与器件归属']
    report['layout'] = layout
    report['facts'] = layout['issues']
    report['missing'].extend(layout['pending'])
    if layout['issues']:
        report['state'] = FAIL
        report['recheck'] = '先整改图面，再核同版整页和局部图、逐脚网表与 ERC，未通过前暂停进入 PCB。'
    elif layout['pending'] or layout['visualCandidates']:
        report['state'] = UNKNOWN
    if layout['visualCandidates']:
        report['missing'].append('放大复核文字与符号包围盒疑点')
    attrs = {(v.get("parentId"), v.get("key")): v.get("value")
             for (t, _), v in page.items() if t == "ATTR"}
    suspects = []
    for key, item in components.items():
        net = attrs.get((key, "Global Net Name"))
        symbol = sections.get(("SYMBOL", attrs.get((key, "Symbol"))), {})
        pins = [(v.get("x"), v.get("y")) for (t, _), v in symbol.items() if t == "PIN"]
        if net and pins == [(0, 0)] and lines:
            point = Point(item["x"], item["y"])
            distance = min(line.distance(point) for line in lines)
            if distance > 1e-6:
                suspects.append(dict(net=net, id=key, xy=[point.x, point.y], wireDistance=distance))
    report.update(sha256=hashlib.sha256(raw).hexdigest(), components=len(components),
                  texts=sum(t == "TEXT" for t, _ in page), wireSegments=len(lines),
                  otherGraphics=graphics, offWire=suspects,
                  scope="检查保存版图面结构，单脚全局符号离线疑点须另查直连引脚")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheet", type=Path)
    parser.add_argument("--require-chinese-frames", action="store_true", default=None)
    args = parser.parse_args()
    try:
        report = inspect_sheet(args.sheet.read_bytes(), args.require_chinese_frames)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps(dict(state=UNKNOWN, reason=str(exc)), ensure_ascii=False))
        raise SystemExit(2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
