"""Discover potential CLI exports, without treating names as version evidence."""
from collections import defaultdict
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from ..core.values import require
from ..workspace.project import checked_path
from .tables import read_table

EXTENSIONS = {".zip",".png",".pdf",".csv",".xlsx"}


def inventory(directory):
    pending, files, visited = [(directory,0)], [], 0
    while pending:
        current, depth = pending.pop()
        for entry in checked_path(current).iterdir():
            visited += 1
            require(visited<=2048, "交付目录项目过多，请指定更小的目录")
            if entry.name.startswith(".") or entry.is_symlink() or entry.is_junction():
                continue
            if entry.is_dir():
                if depth<3 and entry.name.casefold() not in ("evidence","verification","project"):
                    pending.append((entry,depth+1))
            elif entry.suffix.lower() in EXTENSIONS and entry.is_file():
                files.append(entry.relative_to(directory).as_posix())
    require(len(files)<=128, "候选文件超过 128 个，请缩小目录")
    return sorted(files)


def role(path, raw):
    file = PurePosixPath(path)
    suffix = file.suffix.lower()
    stem = re.sub(r"[-_ .]","",file.stem.casefold())
    if suffix in (".csv",".xlsx"):
        if stem in ("smt","贴片","贴片专用"):
            return None
        header = set(read_table(file.name.lower(), raw)[0])
        if {"Designator","Footprint","Quantity","Manufacturer Part","Supplier Part"} <= header:
            return "BOM"+suffix
        if {"Designator","Footprint","Mid X","Mid Y","Layer","Rotation","SMD"} <= header:
            return "Positions"+suffix
    if suffix==".zip":
        with ZipFile(BytesIO(raw)) as z:
            require(len(z.infolist())<=256, "制造包超限")
            if {".gtl",".gbl",".gko"} <= {Path(n).suffix.lower() for n in z.namelist()}:
                return "Gerber-Drill.zip"
    if suffix in (".png",".pdf") and any(t in stem for t in ("schematic","原理图","电路图")):
        return "Schematic"+suffix
    return None


def candidates(archive, expected, binding):
    """Use only archived member names. Resolve disk paths through the caller's checked reader."""
    grouped = defaultdict(list)
    rejected = {}
    count = 0
    for item in archive.infolist():
        if not item.filename.startswith("deliverables/") or item.is_dir():
            continue
        rel = item.filename[len("deliverables/"):]
        path = PurePosixPath(rel)
        if (not rel or path.is_absolute() or path.as_posix()!=rel or ":" in rel or
                len(path.parts)>4 or path.suffix.lower() not in EXTENSIONS or
                any(p.startswith(".") or p.endswith((" ", ".")) or p.casefold() in ("evidence","verification","project") for p in path.parts)):
            continue
        count += 1
        require(count<=128, "工程包候选文件超过 128 个")
        if rel in expected:
            grouped[rel].append(rel)
            continue
        try:
            require(0<item.file_size<=16*1024**2, "交付物大小超限")
            target = role(rel,archive.read(item))
            if target:
                grouped[target].append(rel)
        except Exception as exc:
            rejected[rel] = str(exc)[:100] if type(exc) is ValueError else type(exc).__name__
    binding["candidates"] = {k:sorted(v) for k,v in grouped.items()}
    binding["unrecognized"] = dict(list(rejected.items())[:12])
    return grouped
