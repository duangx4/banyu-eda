"""Check the two PCB versions with their matching schematics and export Gerber + drill sets."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pcbnew as pcb

HERE = Path(__file__).resolve().parent
KICAD = Path(pcb.__file__).resolve().parents[3] / "bin" / "kicad-cli.exe"
PLOT_LAYERS = "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"

def run(*args):
    result = subprocess.run([KICAD, *map(str,args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"KiCad failed with {result.returncode}\n{result.stdout.decode(errors='replace')}")

def check_revision(folder, revision):
    board_file = folder / revision / "Breath555.kicad_pcb"
    design = HERE.parent / "design" / revision
    target = folder / revision
    with tempfile.TemporaryDirectory(prefix="breath555-test-") as temp:
        work = Path(temp)
        board = work / "Breathe.kicad_pcb"
        shutil.copyfile(board_file, board)
        shutil.copyfile(design / "Breathe.kicad_sch", board.with_suffix(".kicad_sch"))
        project = json.loads(board_file.with_suffix(".kicad_pro").read_text("utf-8"))
        project["meta"]["filename"] = "Breathe.kicad_pro"
        board.with_suffix(".kicad_pro").write_text(json.dumps(project), encoding="utf-8")
        report = target / "drc.json"
        run("pcb", "drc", "--severity-all", "--schematic-parity", "--all-track-errors",
            "--format","json","--output",report,board)
        drc = json.loads(report.read_text("utf-8-sig"))
        counts = {key:len(drc[key]) for key in ("violations","unconnected_items","schematic_parity")}
        if any(counts.values()):
            raise RuntimeError(f"{revision}: {counts}. See {report}")
        plot = work / "gerbers"
        plot.mkdir()
        run("pcb","export","gerbers","--layers",PLOT_LAYERS,"--output",str(plot)+"/",board)
        run("pcb","export","drill","--format","excellon","--excellon-separate-th",
            "--output",str(plot)+"/",board)
        extensions={p.suffix for p in plot.iterdir()}
        if not {".gtl",".gbl",".gm1",".drl",".gts",".gbs",".gto"}.issubset(extensions):
            raise ValueError(f"Incomplete fabrication output: {extensions}")
        if not all((plot/f"Breathe-{kind}.drl").is_file() for kind in ("PTH","NPTH")):
            raise ValueError("Missing plated or non-plated drill file")
        archive=target/"Gerber.zip"
        with ZipFile(archive,"w",compression=ZIP_DEFLATED) as z:
            for file in sorted(plot.iterdir()):
                if not file.stat().st_size:
                    raise ValueError(f"Empty plot: {file}")
                z.write(file,file.name)
        with ZipFile(archive) as z:
            if z.testzip():
                raise ValueError("Invalid Gerber CRC")
            files=z.namelist()
    board=pcb.LoadBoard(str(board_file))
    vias=[t for t in board.GetTracks() if isinstance(t,pcb.PCB_VIA)]
    segments=[t for t in board.GetTracks() if not isinstance(t,pcb.PCB_VIA)]
    outline = [item for item in board.GetDrawings() if item.GetLayer() == pcb.Edge_Cuts]
    vertices = [point for line in outline for point in (line.GetStart(), line.GetEnd())]
    dimensions = [pcb.ToMM(max(axis)-min(axis)) for axis in
                  ([p.x for p in vertices], [p.y for p in vertices])]
    return {"board_file":board_file.name,"board_sha256":hashlib.sha256(board_file.read_bytes()).hexdigest(),
            "drc":counts,"dimensions_mm":dimensions,
            "copper_layers":board.GetCopperLayerCount(),"footprints":len(list(board.GetFootprints())),
            "trace_segments":len(segments),"trace_length_mm":round(sum(t.GetLength() for t in segments)/1e6,3),
            "track_widths_mm":sorted({pcb.ToMM(t.GetWidth()) for t in segments}),"vias":len(vias),
            "via_diameters_and_drills_mm":sorted({(pcb.ToMM(t.GetWidth(pcb.F_Cu)),pcb.ToMM(t.GetDrillValue())) for t in vias}),
            "gerber_files":files}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board_directory", nargs="?", type=Path, default=HERE)
    folder=parser.parse_args().board_directory.resolve()
    records={rev:check_revision(folder,rev) for rev in ("v1","v2")}
    first=(folder/"v1/Breath555.kicad_pcb").read_text("utf-8")
    second=(folder/"v2/Breath555.kicad_pcb").read_text("utf-8")
    # Check the complete serialized board, including UUIDs, routed copper and artwork.
    for field, old, new in [("Value","1.5M","3M"),("MPN","RC0603FR-071M5L","RC0603FR-073ML")]:
        tag=f'(property "{field}" "{old}"'
        if first.count(tag) != 1:
            raise ValueError(f"Expected one {tag}")
        first=first.replace(tag, f'(property "{field}" "{new}"')
    if first != second:
        raise ValueError("Other PCB data changed alongside R4")
    records["only_changes"]=["R4.Value","R4.MPN"]
    records["kicad_version"]=pcb.GetBuildVersion()
    (folder/"verification.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(records,ensure_ascii=False))

if __name__=="__main__":
    main()
