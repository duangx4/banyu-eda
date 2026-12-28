"""Read the exported EasyEDA tables as data. Never execute spreadsheet formulae."""
import csv
from io import BytesIO, StringIO
import math
from zipfile import ZipFile

from openpyxl import load_workbook
from shapely.geometry import Point

from ..core.values import require
from .checks import result, UNKNOWN, FAIL, PASS
from .silk import layer

BOM = ("bom/BOM.csv", "bom/BOM.xlsx", "bom/BOM_utf8.csv")
PLACEMENT = ("manufacturing/pick_and_place.csv", "manufacturing/pick_and_place.xlsx")
TABLES = BOM + PLACEMENT


def read_table(name, raw):
    if name.endswith(".xlsx"):
        with ZipFile(BytesIO(raw)) as archive:
            require(sum(i.file_size for i in archive.infolist()) <= 16*1024**2, "工作簿过大")
        book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
        try:
            require(len(book.sheetnames)==1 and book.active.max_column <= 64
                    and book.active.max_row <= 5000, "表格数量或尺寸不支持")
            rows = []
            for row in book.active.rows:
                require(all(c.data_type not in ("f","e") for c in row), "公式或错误单元格待核")
                rows.append(["" if c.value is None else str(c.value) for c in row])
        finally:
            book.close()
    else:
        utf8 = name.endswith("_utf8.csv") or not raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        text = raw.decode("utf-8-sig" if utf8 else "utf-16")
        rows = list(csv.reader(StringIO(text, newline=""), delimiter="," if utf8 else "\t", strict=True))
    while rows and not any(rows[-1]):
        rows.pop()
    require(1 <= len(rows) <= 5000 and rows[0] and len(set(rows[0])) == len(rows[0]), "空表或重复列")
    return rows


def audit(rows, bom, expected):
    header, *body = rows
    fields = ({"Quantity","Manufacturer Part","Supplier Part"} if bom else
              {"Mid X","Mid Y","Layer","Rotation","SMD"})
    require(fields | {"Designator","Footprint"} <= set(header), "缺少必要列")
    errors, seen = [], set()
    for line, values in enumerate(body, 2):
        if len(values) != len(header):
            errors.append(dict(row=line, expectedColumns=len(header), actualColumns=len(values)))
            continue
        data = dict(zip(header, values))
        refs = [r.strip() for r in data["Designator"].split(",")]
        if (bom and data["Quantity"] != str(len(refs))) or (not bom and len(refs)!=1):
            errors.append(dict(row=line, field="Quantity" if bom else "Designator"))
        for ref in refs:
            if ref in seen or ref not in expected:
                errors.append(dict(row=line, ref=ref, field="重复位号" if ref in seen else "未知位号"))
                continue
            seen.add(ref)
            source = expected[ref]
            for field in fields | {"Footprint"}:
                if field=="Quantity":
                    continue
                if source[field] is None or source[field] == "":
                    continue
                value = data[field]
                if field in ("Mid X","Mid Y","Rotation"):
                    try:
                        if field!="Rotation":
                            if not value.endswith("mm"):
                                raise ValueError
                            value = value[:-2]
                        diff = float(value) - source[field]
                        if field=="Rotation":
                            diff = math.remainder(diff,360)
                        ok = abs(diff)<.001
                    except ValueError:
                        ok = False
                else:
                    ok = value == source[field]
                if not ok:
                    errors.append(dict(row=line, ref=ref, field=field))
    # Avoid cascading missing-part errors from a malformed row.
    if not any("actualColumns" in e for e in errors):
        errors.extend(dict(ref=r, field="缺失位号") for r in sorted(expected.keys()-seen))
    return dict(rows=len(body), refs=len(seen), errors=errors[:24], errorCount=len(errors))


def inventory(board, parts):
    expected, mixed = {}, {}
    require(parts.keys()==board.parts.keys(), "器件映射不完整")
    for ref, part in board.parts.items():
        identity = parts[ref]["tableIdentity"]
        mpn, supplier, fp = identity or (None, None, None)
        pads = list(board.pad_primitives(part))
        sides = {side for _,_,_,side,_ in pads}
        require(sides and sides <= {1,12}, "未知装配层")
        if sides=={1,12}:
            mixed[ref] = pads
        expected[ref] = {"Manufacturer Part":mpn, "Supplier Part":supplier, "Footprint":fp,
                         "Mid X":part["xMm"], "Mid Y":-part["yMm"], "Rotation":part["angle"],
                         "Layer":"T", "SMD":"Yes" if sides=={1} else "No"}
    return expected, mixed


def same_table(csv_rows, book_rows, bom):
    # Native exports may add exactly one enrichment column to CSV.
    extra = "Product URL" if bom else "Supplier Part"
    if csv_rows[0] == book_rows[0] + [extra]:
        return [r[:-1] for r in csv_rows] == book_rows
    return csv_rows == book_rows


def tables(board, parts, files, art, *, flat=False):
    expected, mixed = inventory(board, parts)
    missing, parsed, facts = [], {}, {}
    issues = []
    missing.extend("缺器件身份 " + ref for ref, source in expected.items()
                   if not all(source[k] for k in ("Footprint", "Manufacturer Part", "Supplier Part")))
    for name in (BOM[:2] + PLACEMENT if flat else TABLES):
        if name not in files:
            missing.append(name)
            continue
        try:
            rows = read_table(name, files[name])
            facts[name] = audit(rows, name in BOM, expected)
            parsed[name] = rows
            if facts[name]["errorCount"]:
                issues.append(name)
        except Exception as exc:
            missing.append(name + " 格式待核 " + (str(exc)[:100] if type(exc) is ValueError else type(exc).__name__))
    for group in (BOM, PLACEMENT):
        if all(n in parsed for n in group[:2]):
            same = same_table(parsed[group[0]], parsed[group[1]], group == BOM) if flat else parsed[group[0]] == parsed[group[1]]
            facts[group[1]]["matchesNativeCsv"] = same
            if not same:
                issues.append(group[1]+" 与原生 CSV 内容不同")
    assembly = []
    if mixed:
        try:
            paste = layer(art["GTP"])
        except Exception:
            paste = None
            missing.append("钢网 GTP 未核实")
        for ref, pads in mixed.items():
            hits = None if paste is None else sorted(n for _,n,_,_,s in pads
                    if any(g.covers(Point(s.centroid.x, -s.centroid.y)) for g in paste))
            assembly.append(dict(ref=ref, pasteAtPinCenters=hits, smdFlag=expected[ref]["SMD"]))
            missing.append(ref + " 混装，确认钢网与贴片筛选是否漏件")
    return result("TABLE", "BOM 与位置表", FAIL if issues else UNKNOWN if missing else PASS,
                  facts, missing, "错料、漏贴或贴装位置错误",
                  "重导并逐行回读，含逗号的位号字段须正确引用，混装另核工艺",
                  discrepancies=issues, mixedAssembly=assembly, parts=len(expected))
