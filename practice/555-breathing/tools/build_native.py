"""Build the native Breathe project and an incremental R4 revision using the official CLI."""
import argparse
import base64
from contextlib import contextmanager
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

from schematic_layout import format_breathe_schematic

PRACTICE = Path(__file__).resolve().parents[1]
EVENT = PRACTICE.parents[1]
TOOLS = runpy.run_path(str(EVENT / "tools/verify-cli.py"))
cli = TOOLS["cli"]
session = TOOLS["session"]
SPEC = json.loads((PRACTICE / "design/parts.json").read_text("utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def convert(scratch):
    binary = Path(shutil.which("lceda-pro") or shutil.which("easyeda-pro"))
    converters = sorted((binary.parent / "resources/app/assets/chameleon").glob("*/js/convert-node-server.js"))
    converter = converters[-1]
    sch = PRACTICE / "design/v1/Breathe.kicad_sch"
    pcb = PRACTICE / "pcb/v1/Breath555.kicad_pcb"
    inputs = []
    for src in (sch, pcb):
        data = src.read_text("utf-8-sig").replace('(property "MPN"', '(property "Manufacturer Part"')
        if src == sch:
            # These three KiCad ERC assertions would all become the same global power net.
            # Each instance is a single line in the output of build_schematic.py.
            lines = data.splitlines(keepends=True)
            flags = [line for line in lines if line.startswith('(symbol (lib_id "power:PWR_FLAG")')]
            if len(flags) != 3 or any(not line.rstrip().endswith(')') for line in flags):
                raise ValueError("Unexpected KiCad PWR_FLAG representation")
            data = ''.join(line for line in lines if line not in flags)
        inputs.append({"fileName":"Breathe" + src.suffix, "source":data, "decoding":"utf8",
                       "byteSize":len(data.encode('utf-8'))})
    params = {"decodingOptions":{"decodingType":"kicad", "decodingData":inputs},
              "encodingOptions":{"encodingType":"easyeda-pro-2", "savingDirPath":str(scratch),
                                 "savingFileName":"Breathe"}}
    settings = scratch / "converter.json"
    save(settings, params)
    proc = subprocess.run(["node",str(converter),"--cmd","conversion","--params-path",str(settings)],
                          cwd=scratch, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    archive = scratch / "Breathe.epro2"
    if proc.returncode or not archive.is_file():
        raise RuntimeError(proc.stdout[-2500:] + proc.stderr[-1000:])
    return archive, converter.parent.parent.name


def import_native(folder, archive, scratch, report):
    # Opening a local project starts the half-offline desktop backend.
    seed = EVENT / "evidence/2026-12-07-cli/native/regulator/regulator.eprj3"
    blob = base64.b64encode(archive.read_bytes()).decode("ascii")
    script = scratch / "import.js"
    script.write_text("const bytes=Uint8Array.from(atob('" + blob + "'),c=>c.charCodeAt(0));\n" + """
const file = new File([bytes], 'Breathe.epro2');
const result = await eda.sys_FileManager.importProjectByProjectFile(file, 'JLCEDA Pro',
    {importOption:'ImportDocument'}, {operation:'Offline Client Local Path',
    folderPath:__CLI__.args.folder, fileFormat:'eprj3'});
if (!result?.uuid) throw Error('No native project returned by import');
return {name:result.friendlyName, uuid:result.uuid};
""", encoding="utf-8")
    with session(seed, report) as sid:
        report["import"] = cli("invoke","--session",sid,"--code-file",script,
                               "--args",json.dumps({"folder":folder.as_posix()}),"--timeout","90000")
    projects = list(folder.glob("*/*.eprj3"))
    if len(projects) != 1:
        raise RuntimeError(f"Expected one native project, found {projects}")
    return projects[0]


def run_editor(project, phase, report, *, change=None):
    args = json.dumps({"phase": phase, "change": SPEC["v2"] if change is None else change})
    with session(project, report) as sid:
        ready = """const p=await eda.dmt_Project.getCurrentProjectInfo();
        if (!p || !await eda.dmt_Project.waitForReady(p.uuid,2000)) return false;
        const [b]=await eda.dmt_Board.getAllBoardsInfo(); return !!b?.pcb && !!b?.schematic?.page?.length;"""
        deadline = time.monotonic() + 35
        while not cli("invoke","--session",sid,"--code",ready):
            if time.monotonic() > deadline:
                raise RuntimeError("Native board or schematic page did not load")
            time.sleep(.3)
        return cli("invoke","--session",sid,"--code-file",Path(__file__).with_name("editor.js"),
                   "--args",args,"--timeout","115000")


SCHEMATIC_METADATA = {
    "Description", "Footprint", "Manufacturer Part", "Sim.Pins", "UserDocLink",
    "ki_fp_filters", "ki_keywords",
}


def hide_schematic_metadata(path, *, check_only=False):
    """Correct visibility in both imported symbol definitions and page instances."""
    lines = path.read_bytes().splitlines(keepends=True)
    doc_type = None
    hidden = {}
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        header, raw = line.rstrip(b"\r\n").removesuffix(b"|").split(b"||", 1)
        kind = json.loads(header)["type"]
        if kind == "DOCHEAD":
            doc_type = json.loads(raw)["docType"]
        if doc_type not in {"SYMBOL", "SCH_PAGE"} or kind != "ATTR" or not raw:
            continue
        attr = json.loads(raw)
        key = attr["key"]
        if key in SCHEMATIC_METADATA and (attr.get("keyVisible") or attr.get("valueVisible")):
            attr.update(keyVisible=False, valueVisible=False)
            ending = line[len(line.rstrip(b"\r\n")):]
            payload = json.dumps(attr, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            lines[index] = header + b"||" + payload + b"|" + ending
            hidden[key] = hidden.get(key, 0) + 1
    if hidden and not check_only:
        path.write_bytes(b"".join(lines))
    return hidden


def migrate_board_settings(project):
    """Carry the KiCad via constraints and the two intentional open pins into native format."""
    source, = project.parent.rglob("*.epcb2")
    lines = source.read_text("utf-8-sig").splitlines(keepends=True)
    doc_type = None
    fixes = {"viaRule": 0, "openPins": []}
    open_pins = {"unconnected-(U1-STAT-Pad1)": "U1.1", "unconnected-(U2-DISCH-Pad7)": "U2.7"}
    for idx, line in enumerate(lines):
        if "||" not in line:
            continue
        header, raw = line.rstrip("\r\n").removesuffix("|").split("||", 1)
        meta, body = json.loads(header), json.loads(raw)
        if meta["type"] == "DOCHEAD":
            doc_type = body["docType"]
        if doc_type != "PCB":
            continue
        if meta["type"] == "RULE" and json.loads(meta["id"]) == ["RULE", "RADIUS", "viaSize"]:
            rule = body["ruleContext"]
            # Native fields are radii in mil. pcb/build_board.py specifies diameters in mm.
            rule.update({key: mm / 0.0508 for key, mm in
                         {"minRadius":0.60, "defRadius":0.70, "minInner":0.30, "defInner":0.35}.items()})
            fixes["viaRule"] += 1
        elif meta["type"] == "PAD_NET" and body["padNet"] in open_pins:
            fixes["openPins"].append(open_pins[body["padNet"]])
            body["padNet"] = ""
        else:
            continue
        lines[idx] = header + "||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|\n"
    if fixes["viaRule"] != 1 or set(fixes["openPins"]) != set(open_pins.values()):
        raise ValueError(f"Unexpected native board mapping: {fixes}")
    source.write_bytes("".join(lines).encode("utf-8"))
    return fixes


def export(project, target, report):
    result = run_editor(project, "inspect", report)
    for key, name in (("bom","BOM.csv"),("netlist","netlist.json"),("pcbNetlist","pcb-netlist.json"),("gerber","Gerber.zip")):
        TOOLS["export_file"](result.pop(key), target / name)
    save(target / "editor-checks.json", result)
    if result["erc"] or result["drc"]["state"] != "passed" or result["drc"]["violations"]:
        raise RuntimeError(f"Native rule check failed; see {target / 'editor-checks.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="New directory to contain both revisions")
    out = parser.parse_args().output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    v1, v2 = out / "v1", out / "v2"
    v1.mkdir()
    v2.mkdir()
    report = {"sessions":[]}
    try:
        with tempfile.TemporaryDirectory(prefix="eda-breathe-") as tmp:
            scratch = Path(tmp)
            archive, report["converter"] = convert(scratch)
            p1 = import_native(v1, archive, scratch, report)
            report["boardImport"] = migrate_board_settings(p1)
        report["schematicDisplay"] = {source.name: hide_schematic_metadata(source)
                                      for source in p1.parent.rglob("*")
                                      if source.suffix in {".esch2", ".epcb2"}}
        page, = p1.parent.rglob("*.esch2")
        report["schematicLayout"] = format_breathe_schematic(page)
        report["synchronized"] = run_editor(p1, "sync", report)
        export(p1, v1, report)
        target = v2 / p1.parent.name
        shutil.copytree(p1.parent, target)
        p2 = target / p1.name
        report["change"] = run_editor(p2, "revise", report)
        export(p2, v2, report)
        report["doctor"] = cli("doctor")
        report["mode"] = cli("mode","query")
        subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("verify_native.py")),
                        str(out)], check=True)
    finally:
        save(out / "cli-run.json", report)


if __name__ == "__main__":
    main()
