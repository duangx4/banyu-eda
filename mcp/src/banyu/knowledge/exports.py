"""Opt-in workspace files. Digest agreement is not authentication."""
import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
from shapely.geometry import box, Point

from ..workspace.project import checked_path, stable_read
from ..core.values import require
from .silk import check_layers
from .tables import BOM, PLACEMENT, TABLES, tables
from .fabrication import vias
from .manufacturing import PTH, NPTH, VIA, drill_overlap, paste, targets
from .discovery import candidates, inventory, role
from .checks import result, UNKNOWN


def unique(pairs):
    data = {}
    for k, v in pairs:
        require(k not in data, "重复的 JSON 字段")
        data[k] = v
    return data


def read(root, relative, suffix, size=16*1024**2):
    path = Path(relative)
    require(not path.anchor and ".." not in path.parts and ":" not in str(path)
            and path.suffix.lower() == suffix, "请指定工作区内相对路径及正确后缀")
    target = checked_path(root / path)
    require(target.is_relative_to(root) and target.is_file() and 0 < target.stat().st_size <= size,
            "文件不在工作区内、为空或超限")
    raw = stable_read(target)
    require(len(raw) <= size, "文件过大")
    return raw


def positions(board):
    centers, labels = {}, {}
    for ref, part in board.parts.items():
        for _, number, _, _, shape in board.pad_primitives(part):
            if number:
                centers[f"{ref}.{number}"] = Point(shape.centroid.x, -shape.centroid.y)
    for (kind, _), attr in board.pcb.items():
        if (kind == "ATTR" and attr.get("key") == "Designator" and attr.get("valueVisible")
                and attr.get("layerId") == 3 and attr.get("origin") == "LEFT_BOTTOM"
                and attr.get("angle") == 0 and not attr.get("mirror")):
            x, y, h = (attr[k]*0.0254 for k in ("x", "y", "fontSize"))
            ref = attr["value"]
            labels[ref] = box(x-h*0.1, y-h*0.1, x+h*len(ref), y+h*1.1)
    return centers, labels


def verified_artwork(data, plan, unrecognized_drills=None):
    record = json.loads(data, object_pairs_hook=unique)
    require(isinstance(record, dict) and record.get('format') == 'banyu-gerber-v2'
            and record.get('projectSha256') == plan['projectSha256']
            and record.get('pcbSha256') == plan['pcbSha256'],
            '旧记录或导出与当前工程、PCB 不符，请用 export_preview.py 重新导出')
    raw = base64.b64decode(record['gerber'], validate=True)
    require(0 < len(raw) <= 8 * 1024**2 and sha256(raw).hexdigest() == record['gerberSha256'],
            'Gerber 大小或摘要不匹配')
    return artwork(raw, unrecognized_drills), record['gerberSha256']


PROBE = 'FlyingProbeTesting.json'


def artwork(raw, unrecognized_drills=None):
    art = {}
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(len(entries) <= 256 and sum(i.file_size for i in entries) <= 64*1024**2, "制造包超限")
        for item in entries:
            ext = Path(item.filename).suffix.upper()[1:]
            if Path(item.filename).name.casefold() == PROBE.casefold():
                ext = PROBE
            if ext == "DRL":
                name = Path(item.filename).name.casefold()
                ext = next((n for n in (PTH, NPTH, VIA) if n.casefold()==name), None)
                if not ext:
                    if unrecognized_drills is not None:
                        unrecognized_drills.append(item.filename)
                    continue
            if ext not in ("GTO", "GTS", "GBO", "GBS", "GKO", "GTL", "GBL", "GTP", "GBP",
                           PTH, NPTH, VIA, PROBE) and not (
                    ext.startswith("G") and any(c.isdigit() for c in ext)):
                continue
            require(ext not in art and 0 < item.file_size <= 4*1024**2, "图层重复、为空或过大")
            art[ext] = archive.read(item)
    return art


def overlay_facts(art, board):
    centers, labels = positions(board)
    rows = [check_layers(art, "top", centers, labels)]
    if "GBO" in art or "GBS" in art:
        rows.append(check_layers(art, "bottom"))
    for row in rows:
        for field in ("facts", "near", "boundary"):
            if isinstance(row.get(field), list):
                row[field + "Count"] = len(row[field])
                row[field] = row[field][:12]
                for hit in row[field]:
                    if "strokes" in hit:
                        hit["strokes"] = hit["strokes"][:24]
    return rows


FLAT = {"Gerber-Drill.zip": "manufacturing/gerber.zip", "Schematic.png": "schematic/schematic.png",
        "Schematic.pdf": "schematic/schematic.pdf", "BOM.csv": BOM[0], "BOM.xlsx": BOM[1],
        "Positions.csv": PLACEMENT[0], "Positions.xlsx": PLACEMENT[1]}


def reason(exc):
    if isinstance(exc, FileNotFoundError):
        return "文件缺失"
    return str(exc)[:150] if type(exc) is ValueError else type(exc).__name__


def flat_delivery(root, prefix, plan, binding):
    """Only trust byte agreement with one explicitly checksummed project bundle."""
    directory = checked_path(root / prefix)
    require(directory.is_relative_to(root) and directory.is_dir(), "交付目录无效")
    binding.update(format="flat", expected=list(FLAT), found=inventory(directory), resolved={},
                   nextAction="核对 SHA256SUMS.txt 中唯一工程 ZIP，内含 project/ 与 deliverables/，或提供 verification/final_verification_summary.json。")
    index = prefix / "SHA256SUMS.txt"
    binding["checking"] = index.as_posix()
    sums = read(root, index, ".txt", 65536)
    records = [line.split(maxsplit=1) for line in sums.decode("utf-8-sig").splitlines() if line.strip()]
    packages = [(digest, name) for digest, name in records
                if name.lower().endswith(".zip") and name not in FLAT]
    require(len(packages)==1, "需唯一工程压缩包摘要")
    digest, name = packages[0]
    require(Path(name).name == name and ":" not in name, "压缩包必须位于交付目录")
    binding["checking"] = name
    package = read(root, prefix/name, ".zip", 64*1024**2)
    require(sha256(package).hexdigest()==digest.lower(), "压缩包与摘要不符")
    files = {}
    with ZipFile(BytesIO(package)) as archive:
        entries = archive.infolist()
        require(len(entries)<=2048 and sum(i.file_size for i in entries)<=128*1024**2, "工程包超限")
        names = archive.namelist()
        require(len({n.casefold() for n in names}) == len(names) and
                all("\\" not in n and ".." not in n.split("/") for n in names), "压缩包路径重复或不规范")
        require({n[8:] for n in names if n.startswith("project/") and not n.endswith("/")} == set(plan["files"]),
                "压缩包与绑定工程文件列表不一致")
        for item, expected in plan["files"].items():
            binding["checking"] = "project/" + item
            require(sha256(archive.read("project/"+item)).hexdigest()==expected, "工程版本不一致，请重新导出")
        binding.update(packageSha256=digest.lower(), projectFiles=len(plan["files"]))
        grouped = candidates(archive, FLAT, binding)
        for canonical, key in FLAT.items():
            filename = canonical
            try:
                choices = grouped[canonical]
                require(choices, "工程包内缺失对应交付物")
                require(len(choices)==1, "同类交付物存在多个候选，请核对 candidates 后重新打包")
                filename = choices[0]
                binding["resolved"][canonical] = filename
                suffix = Path(filename).suffix.lower()
                raw = read(root, prefix/filename, suffix)
                require(archive.read("deliverables/"+filename)==raw, "与工程包内文件不一致，重新导出并打包")
                if suffix in (".csv",".xlsx") and filename==canonical:
                    require(role(filename,raw)==canonical, "表头与文件用途不一致")
                if suffix==".pdf":
                    require(raw.startswith(b"%PDF-"), "PDF 文件头错误")
            except Exception as exc:
                binding["invalid"].append(filename)
                binding["diagnostics"][filename] = reason(exc)
                continue
            files[key] = raw
            binding["artifacts"][filename] = sha256(raw).hexdigest()
    binding.pop("checking")
    def unchanged():
        return (read(root, index, ".txt", 65536)==sums and
                read(root, prefix/name, ".zip", 64*1024**2)==package and
                all(read(root, prefix/n, Path(n).suffix.lower())==files[FLAT[label]]
                    for label,n in binding["resolved"].items() if FLAT[label] in files))
    return files, unchanged


def delivery(root, folder, plan, board, parts, shield):
    prefix = Path(folder)
    index = prefix / "verification/final_verification_summary.json"
    binding = dict(status="unverified", folder=prefix.as_posix(), sourceAuthenticated=False,
                   artifacts={}, invalid=[], diagnostics={}, checking=index.as_posix())
    try:
        require(not prefix.anchor and ".." not in prefix.parts and ":" not in str(prefix), "需工作区相对路径")
        # Never downgrade an existing verification index that failed validation.
        directory = checked_path(root/prefix)
        if (directory/"verification").exists():
            checked_path(directory/"verification")
        try:
            (root/index).lstat()
        except FileNotFoundError:
            return finish_flat(root, prefix, plan, board, parts, shield, binding)
        return indexed_delivery(root, folder, plan, board, parts, shield)
    except Exception as exc:
        binding.update(reason=reason(exc), artifacts={}, status="unverified")
        binding.setdefault("nextAction", "核对 checking 指向的清单、工程文件摘要和交付格式后重导。")
        return binding, None, [], None


def finish_flat(root, prefix, plan, board, parts, shield, binding):
    files, unchanged = flat_delivery(root, prefix, plan, binding)
    render, rows, art = inspect_files(files, board, parts, shield, binding, flat=True)
    require(unchanged(), "审查时交付文件已变化")
    if not binding["invalid"]:
        binding.update(status="digest_match", nextAction="摘要一致仅证明同包，PDF 只核对文件头及摘要，仍需人工审图。")
    return binding, render, rows, art


def indexed_delivery(root, folder, plan, board, parts, shield):
    """Read existing final_verification_summary format, ignoring every reported verdict."""
    prefix = Path(folder)
    index = prefix / "verification/final_verification_summary.json"
    summary = read(root, index, ".json", 1024**2)
    obj = json.loads(summary, object_pairs_hook=unique)
    records = obj["filesSha256"]
    require(isinstance(records, dict), "缺少版本记录")
    for name, expected in plan["files"].items():
        matches = [v for k, v in records.items() if k.replace(chr(92), "/").endswith("/" + name) or k == name]
        require(matches == [expected], "交付清单与当前工程不一致或记录不唯一")
    result = dict(status="digest_match", sourceAuthenticated=False,
                  indexSha256=sha256(summary).hexdigest(), artifacts={}, invalid=[], diagnostics={}, folder=prefix.as_posix())
    files = {}
    for name in ("manufacturing/gerber.zip", "schematic/schematic.png", *TABLES):
        if name not in obj["deliverables"]:
            continue
        try:
            file = read(root, prefix / name, Path(name).suffix)
            digest = sha256(file).hexdigest()
            entry = obj["deliverables"][name]
            require(entry["sha256"] == digest and entry["bytes"] == len(file), "交付文件已变化")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            result["diagnostics"][name] = reason(exc)
            result["invalid"].append(name)
            result["status"] = "unverified"
            continue
        result["artifacts"][name] = digest
        files[name] = file
    render, rows, art = inspect_files(files, board, parts, shield, result, flat=False)
    require(read(root, index, ".json", 1024**2) == summary and
            all(read(root, prefix/name, Path(name).suffix) == raw for name, raw in files.items()),
            "审查时交付文件已变化")
    return result, render, rows, art


def inspect_files(files, board, parts, shield, binding, *, flat):
    def invalid(key, exc):
        name = next((n for n, k in FLAT.items() if k == key), key) if flat else key
        name = binding.get("resolved", {}).get(name, name)
        binding["invalid"].append(name)
        binding["diagnostics"][name] = reason(exc)
        binding["status"] = "unverified"

    render = files.get("schematic/schematic.png")
    if render:
        try:
            with Image.open(BytesIO(render)) as image:
                require(image.format == "PNG", "整页图格式错误")
                image.verify()
        except Exception as exc:
            invalid("schematic/schematic.png", exc)
            render = None
    raw = files.get("manufacturing/gerber.zip")
    art, rows = None, []
    if raw:
        try:
            unrecognized_drills = []
            art = artwork(raw, unrecognized_drills)
            require(art, "未找到受支持制造层")
        except Exception as exc:
            invalid("manufacturing/gerber.zip", exc)
        if art:
            try:
                rows.extend(overlay_facts(art, board))
            except Exception as exc:
                rows.append(result_for_missing("08", "制造层", exc))
    if art:
        try:
            rows.append(drill_overlap(art, unrecognized_drills))
        except Exception as exc:
            rows.append(result_for_missing("DRILL", "制造包孔表", exc))
        for ref in targets(parts):
            try:
                rows.append(paste(board, ref, art))
            except Exception as exc:
                rows.append(result_for_missing("PASTE", ref, exc))
        try:
            rows.append(vias(board, art, shield))
        except Exception as exc:
            rows.append(result_for_missing("09", "固定铜面过孔", exc))
    try:
        rows.append(tables(board, parts, files, art, flat=flat))
    except Exception as exc:
        rows.append(result_for_missing("TABLE", "BOM 与位置表", exc))
    return render, rows, art


def result_for_missing(rule, target, exc):
    reason = str(exc)[:120] if type(exc) is ValueError else type(exc).__name__
    return result(rule, target, UNKNOWN, [], [reason], "证据不足", "核对同版交付与保存对象")
