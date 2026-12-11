"""Build the two-layer PCB from the common schematic parts table. Run with KiCad's Python."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import pcbnew as pcb

HERE = Path(__file__).resolve().parent
KICAD = Path(pcb.__file__).resolve().parents[3]
PARTS = HERE.parent / "design" / "parts.json"

# mm in board coordinates, KiCad rotations in degrees, reference offsets in mm.
PLACEMENT = {
    "J1": (107.0, 104.6, 0, 0, -5.0),
    "J2": (105.0, 84.6, 0, 1, -3.5),
    "SW1": (120.7, 105.4, 0, 0, -5.4),
    "U1": (108.7, 94.5, 0, 0, -2.2),
    "U2": (121.5, 90.4, 0, 0, -3.4),
    "U3": (134.0, 94.5, 0, 0, -2.2),
    "R1": (105.0, 97.8, 0, -2.3, 0),
    "R2": (109.3, 97.8, 180, 2.3, 0),
    "R3": (112.4, 92.9, 0, 2.3, 0),
    "R4": (116.4, 91.2, 90, -1.9, 0),
    "R5": (124.0, 97.0, 0, 0, 1.3),
    "R6": (129.0, 98.7, 0, 0, 1.35),
    "R7": (135.9, 89.0, 0, 0, 1.35),
    "C1": (112.5, 95.2, 0, 2.4, 0),
    "C2": (104.4, 94.7, 180, 0, -1.5),
    "C3": (115.6, 87.4, 0, 0, -1.4),
    "C4": (127.1, 92.1, 0, 2.3, 0),
    "C5": (123.9, 86.1, 0, 0, -1.4),
    "C6": (129.5, 95.4, 90, -2.2, 0),
    "C7": (137.4, 96.6, 90, 0, 2.1),
    "D1": (135.0, 84.0, 0, 0, -1.5),
}
# Chamfered corners. J1's library drawing marks PCB Edge at connector y + 3.4 mm.
CORNERS = [(101,80), (139,80), (140,81), (140,107),
           (139,108), (101,108), (100,107), (100,81)]

def xy(x, y):
    return pcb.VECTOR2I(pcb.FromMM(x), pcb.FromMM(y))

def label(board, text, x, y, height=0.85):
    item = pcb.PCB_TEXT(board)
    item.SetText(text)
    item.SetTextSize(xy(height,height))
    item.SetTextThickness(pcb.FromMM(0.15))
    item.SetTextAngle(pcb.EDA_ANGLE(0,pcb.DEGREES_T))
    item.SetLayer(pcb.F_SilkS)
    item.SetPosition(xy(x,y))
    board.Add(item)

def outline(board):
    for a,b in zip(CORNERS, CORNERS[1:]+CORNERS[:1]):
        line = pcb.PCB_SHAPE(board)
        line.SetShape(pcb.SHAPE_T_SEGMENT)
        line.SetStart(xy(*a))
        line.SetEnd(xy(*b))
        line.SetLayer(pcb.Edge_Cuts)
        line.SetWidth(pcb.FromMM(0.05))
        board.Add(line)

def populate(parts):
    board = pcb.BOARD()
    board.SetCopperLayerCount(2)
    settings = board.GetDesignSettings()
    settings.m_MinClearance = pcb.FromMM(0.20)
    settings.m_TrackMinWidth = pcb.FromMM(0.20)
    settings.m_ViasMinSize = pcb.FromMM(0.60)
    settings.m_MinThroughDrill = pcb.FromMM(0.30)
    settings.m_CopperEdgeClearance = pcb.FromMM(0.40)
    default = board.GetAllNetClasses()["Default"]
    default.SetClearance(pcb.FromMM(0.22))
    default.SetTrackWidth(pcb.FromMM(0.27))
    default.SetViaDiameter(pcb.FromMM(0.70))
    default.SetViaDrill(pcb.FromMM(0.35))
    outline(board)
    nets = {}
    if parts.keys() != PLACEMENT.keys():
        raise ValueError("Schematic references and placement differ")
    for ref, item in parts.items():
        lib, name = item["footprint"].split(":")
        library = KICAD / "share" / "kicad" / "footprints" / (lib+".pretty")
        fp = pcb.FootprintLoad(str(library),name)
        if not fp:
            raise ValueError(f"Footprint not found: {lib}:{name}")
        fp.SetFPID(pcb.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(item["value"])
        fp.SetPath(pcb.KIID_PATH("/"+item["uuid"]))
        fp.SetSheetname("/")
        fp.SetSheetfile("Breathe.kicad_sch")
        x,y,rotation,dx,dy = PLACEMENT[ref]
        fp.SetPosition(xy(x,y))
        fp.SetOrientationDegrees(rotation)
        ref_text = fp.Reference()
        ref_text.SetTextAngle(pcb.EDA_ANGLE(0,pcb.DEGREES_T))
        ref_text.SetTextSize(xy(0.8,0.8))
        ref_text.SetTextThickness(pcb.FromMM(0.15))
        ref_text.SetPosition(xy(x+dx,y+dy))
        pins = item["pins"]
        seen = set()
        for pad in fp.Pads():
            number = pad.GetNumber()
            if not number:
                continue
            seen.add(number)
            netname = pins[number]
            if netname:
                if netname not in nets:
                    nets[netname] = pcb.NETINFO_ITEM(board, netname)
                    board.Add(nets[netname])
                pad.SetNet(nets[netname])
        if set(pins) != seen:
            raise ValueError(f"{ref}: pad/pin mismatch {set(pins)^seen}")
        board.Add(fp)

    label(board,"BAT 1S",112.0,82.7)
    label(board,"+",102.0,84.4)
    label(board,"-",110.1,84.4)
    label(board,"CHG",115.8,101.0)
    label(board,"RUN",125.7,101.0)
    label(board,"555 BREATH",120.8,82.5,1.05)
    label(board,"Li-ion 1S",132.7,103.8)
    label(board,"5V",110.9,100.0)
    return board

def save_project_rules(path, revision):
    project = json.loads((PARTS.parent/revision/"Breathe.kicad_pro").read_text("utf-8"))
    project["meta"] = {"filename": path.name, "version": 3}
    project["board"] = {"design_settings": {"meta": {"version": 2}, "rules": {
        "min_clearance": 0.20, "min_track_width": 0.20, "min_via_diameter": 0.60,
        "min_through_hole_diameter": 0.30, "min_via_annular_width": 0.15,
        "min_copper_edge_clearance": 0.40
    }}}
    project["net_settings"] = {"meta": {"version": 5}, "classes": [{
        "name": "Default", "clearance": 0.22, "track_width": 0.27, "via_diameter": 0.70,
        "via_drill": 0.35, "wire_width": 6, "bus_width": 12
    }]}
    path.write_text(json.dumps(project,ensure_ascii=False,indent=2),encoding="utf-8")

def save_versions(board, design, output):
    # Include the schematic's isolated, named no-connect pads for KiCad parity.
    netlist = ET.parse(PARTS.parent / "v1" / "netlist.xml")
    for net in netlist.findall("./nets/net"):
        name = net.get("name")
        if name.startswith("unconnected-("):
            nodes = net.findall("node")
            if len(nodes) != 1:
                raise ValueError(f"Unexpected multi-pad NC net {name}")
            pin = nodes[0]
            pad = board.FindFootprintByReference(pin.get("ref")).FindPadByNumber(pin.get("pin"))
            item = pcb.NETINFO_ITEM(board,name)
            board.Add(item)
            pad.SetNet(item)
    for fp in board.GetFootprints():
        fp.SetSheetfile("Breathe.kicad_sch")
        field = pcb.PCB_FIELD(fp, pcb.FIELD_T_USER, "MPN")
        field.SetText(design["parts"][fp.GetReference()]["mpn"])
        field.SetVisible(False)
        field.SetPosition(fp.GetPosition())
        field.SetLayer(pcb.F_Fab)
        fp.Add(field)
    for revision in ("v1","v2"):
        target=output/revision
        target.mkdir(exist_ok=True)
        if revision=="v2":
            part=board.FindFootprintByReference(design["v2"]["ref"])
            part.SetValue(design["v2"]["value"])
            part.GetField("MPN").SetText(design["v2"]["mpn"])
        file=target/"Breath555.kicad_pcb"
        if not pcb.SaveBoard(str(file),board):
            raise RuntimeError(f"Save failed at {file}")
        save_project_rules(file.with_suffix(".kicad_pro"), revision)
        print(file, flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--router",default=os.environ.get("FREEROUTING_CLI") or shutil.which("freerouting-cli"))
    opts=parser.parse_args()
    if not opts.router:
        parser.error("Set FREEROUTING_CLI to the Freerouting CLI v2.6.0 executable")
    output=opts.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    design=json.loads(PARTS.read_text("utf-8"))
    board=populate(design["parts"])
    with tempfile.TemporaryDirectory(prefix="breath555-route-") as temp:
        scratch=Path(temp)
        dsn=scratch/"breath.dsn"
        ses=scratch/"breath.ses"
        if not pcb.ExportSpecctraDSN(board,str(dsn)):
            raise RuntimeError("Could not export KiCad routing exchange")
        subprocess.run([opts.router,"-de",str(dsn),"-do",str(ses),"-mp","30","-mt","1"],
                       cwd=scratch, check=True, stdout=(output/"router.log").open("w",encoding="utf-8"),
                       stderr=subprocess.STDOUT, timeout=240)
        if not ses.is_file() or not pcb.ImportSpecctraSES(board,str(ses)):
            raise RuntimeError("Router returned no importable result")
    save_versions(board,design,output)

if __name__=="__main__":
    main()
