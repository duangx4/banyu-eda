"""Exercise the official desktop CLI against an isolated copy of the regulator project."""
import argparse
import base64
import csv
import hashlib
import io
import json
import shutil
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

EVENT = Path(__file__).resolve().parents[1]
EXAMPLE = EVENT / "evidence" / "2026-12-07-cli" / "pass"
BASELINE = EVENT / "evidence" / "2026-12-07-cli" / "native" / "regulator"
EDITOR_SCRIPT = Path(__file__).with_name("cli-roundtrip.js")


def cli(*args):
    binary = shutil.which("lceda-pro") or shutil.which("easyeda-pro")
    if not binary:
        raise RuntimeError("Desktop CLI is missing from PATH")
    proc = subprocess.run([binary, *map(str, args)], capture_output=True,
                          encoding="utf-8", timeout=130)
    if not proc.stdout.strip():
        raise RuntimeError(proc.stderr or "CLI returned no JSON")
    result = json.loads(proc.stdout)
    if proc.returncode or not result.get("ok"):
        raise RuntimeError(result.get("error", proc.stderr))
    return result["value"]


@contextmanager
def session(project, report):
    opened = cli("open", "--path", project, "--headless", "true")
    sid = opened["sessionId"]
    record = {"sessionId": sid, "closed": False}
    report["sessions"].append(record)
    try:
        if Path(opened["path"]).resolve() != project or not opened["headless"]:
            raise RuntimeError("CLI opened a different project or window type")
        yield sid
    finally:
        closed = cli("session", "close", "--session", sid, "--destroy", "true")
        record["closed"] = closed["status"] == "closed"
        if not record["closed"]:
            raise RuntimeError("CLI could not close the test session")


def inspect(sid, phase, marker):
    # A newly created renderer can accept invoke before the project tree is available.
    ready = """const p = await eda.dmt_Project.getCurrentProjectInfo();
               if (!p || !await eda.dmt_Project.waitForReady(p.uuid, 2000)) return false;
               return (await eda.dmt_Board.getAllBoardsInfo()).length === 1;"""
    deadline = time.monotonic() + 30
    while not cli("invoke", "--session", sid, "--code", ready):
        if time.monotonic() >= deadline:
            raise RuntimeError("Regulator project tree did not load within 30 seconds")
        time.sleep(0.3)
    args = json.dumps({"phase": phase, "marker": marker})
    return cli("invoke", "--session", sid, "--code-file", EDITOR_SCRIPT,
               "--args", args, "--timeout", "110000")


def bom_parts(path):
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = raw.decode(encoding)
    delimiter = "\t" if "\t" in text.splitlines()[0] else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    parts = {}
    for row in rows:
        refs = [ref.strip() for ref in row["Designator"].split(",")]
        if int(row["Quantity"]) != len(refs):
            raise ValueError(f"Quantity mismatch for {refs}")
        for ref in refs:
            if not ref or ref in parts or not row["Footprint"]:
                raise ValueError(f"Missing or duplicate ref or footprint for {ref!r}")
            parts[ref] = row["Footprint"]
    return len(rows), parts


def export_file(payload, path):
    data = base64.b64decode(payload["base64"], validate=True)
    if len(data) != payload["size"] or not data:
        raise ValueError(f"Incomplete export: {path}")
    path.write_bytes(data)


def check(output):
    now = datetime.now().astimezone()
    output.mkdir(parents=True, exist_ok=False)
    marker = "CLI round-trip " + uuid4().hex[:12]
    report = {"time": now.isoformat(timespec="seconds"), "marker": marker, "sessions": [], "passed": False}
    try:
        report["doctor"] = cli("doctor")
        if not (report["doctor"]["connected"] and report["doctor"]["versionMatch"]):
            raise RuntimeError("Open the matching desktop client before running this check")
        report["mode"] = cli("mode", "query")["mode"]
        project_dir = output / "regulator"
        shutil.copytree(BASELINE, project_dir)
        project = project_dir / "regulator.eprj3"
        page = project_dir / "sch" / "Schematic1" / "P1.esch2"
        before = page.read_bytes()
        if marker.encode() in before:
            raise RuntimeError("Fixture already contains this marker")
        with session(project, report) as sid:
            report["write"] = inspect(sid, "write", marker)
        after = page.read_bytes()
        if before == after or marker.encode() not in after:
            raise RuntimeError("No persisted text in the .esch2 file")
        report["pageSha256"] = {"before": hashlib.sha256(before).hexdigest(),
                                "after": hashlib.sha256(after).hexdigest()}
        with session(project, report) as sid:
            data = inspect(sid, "read", marker)
        if report["sessions"][0]["sessionId"] == report["sessions"][1]["sessionId"]:
            raise RuntimeError("Expected a new session")
        if data["texts"] != report["write"]["after"]:
            raise RuntimeError("Text count or marker ID changed after reopening")
        export_file(data.pop("bom"), output / "BOM.csv")
        export_file(data.pop("gerber"), output / "Gerber.zip")
        pcb_refs = data.pop("designators")
        report["reopened"] = data
        rows, expected = bom_parts(EXAMPLE / "BOM.csv")
        new_rows, actual = bom_parts(output / "BOM.csv")
        if len(expected) != 39 or expected != actual:
            raise RuntimeError("BOM designators or footprints differ from the 39-part reference")
        if sorted(pcb_refs) != sorted(expected):
            raise RuntimeError(f"PCB designators differ: {sorted(pcb_refs)}")
        report["bom"] = {"referenceRows": rows, "exportRows": new_rows, "matchedParts": len(actual),
                         "matchedPcbDesignators": len(pcb_refs)}
        with ZipFile(output / "Gerber.zip") as archive:
            if archive.testzip():
                raise RuntimeError("Bad CRC in Gerber export")
            files = {i.filename: i.file_size for i in archive.infolist() if not i.is_dir()}
            needed = ["Gerber_TopLayer.GTL", "Gerber_BottomLayer.GBL", "Gerber_BoardOutlineLayer.GKO",
                      "Drill_PTH_Through.DRL", "Drill_NPTH_Through.DRL"]
            if not all(files.get(name) for name in needed):
                raise RuntimeError(f"Missing Gerber layer or drill file: {list(files)}")
            report["gerberFiles"] = files
        report["passed"] = True
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, help="New directory for this run")
    folder = parser.parse_args().output or EVENT / "evidence" / datetime.now().strftime("cli-%Y%m%d-%H%M%S-%f")
    check(folder.resolve())
    print(f"PASS  {folder.resolve() / 'result.json'}")
