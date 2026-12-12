"""Replace J2 in an isolated native V1 project and verify it after reopening."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil

from inspect_baseline import BASELINE, EXPECTED_MPN, baseline_hashes, cli, export, save
from build_native import TOOLS, hide_schematic_metadata, run_editor
from schematic_layout import format_breathe_schematic
from verify_native import bom, differences, gerber, netlist_pins, pcb_contents, read_json

OLD_VALUE, NEW_VALUE = "B2B-PH-K", "S2B-PH-K"
NEW_MPN = "S2B-PH-K-S(LF)(SN)"
OLD_FOOTPRINT = "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical"
NEW_FOOTPRINT = "Banyu:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal"


def source_records(path):
    document = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for line in stream:
            if not line.strip():
                yield document, None, None, line
                continue
            header, body = line.rstrip("\r\n").removesuffix("|").split("||", 1)
            header = json.loads(header)
            body = json.loads(body) if body else None
            if header["type"] == "DOCHEAD":
                document = body
            yield document, header, body, line


def native_path(points_mm):
    # Assembly drawing view from the top. Pin 1 is (0, 0) and native Y points up.
    coords = [round(value * sign / 0.0254, 5) for x, y in points_mm
              for value, sign in ((x, 1), (y, -1))]
    return [*coords[:2], "L", *coords[2:]]


def footprint_id(records, title):
    (footprint,) = [doc["uuid"] for doc, h, d, _ in records if h and d
                    and h["type"] == "META" and doc["docType"] == "FOOTPRINT"
                    and d.get("title") == title]
    return footprint


def footprint_pads(records, footprint):
    return {d["num"]: d for doc, h, d, _ in records if h and d and h["type"] == "PAD"
            and doc["uuid"] == footprint}


def rewrite_source(path):
    records = list(source_records(path))
    footprint = footprint_id(records, OLD_FOOTPRINT)
    (device,) = [doc["uuid"] for doc, h, d, _ in records if h and d
                 and h["type"] == "META" and doc["docType"] == "DEVICE"
                 and d.get("attributes", {}).get("Footprint") == footprint]
    owners = {d["parentId"] for doc, h, d, _ in records if h and d
              and doc["docType"] in {"SCH_PAGE", "PCB"} and h["type"] == "ATTR"
              and d["key"] in {"Device", "Footprint"} and d["value"] in {device, footprint}}
    (ref_owner,) = [d["parentId"] for doc, h, d, _ in records if h and d
                    and doc["docType"] in {"SCH_PAGE", "PCB"} and h["type"] == "ATTR"
                    and d["key"] == "Designator" and d["value"] == "J2"]
    if owners != {ref_owner}:
        raise ValueError(f"{path}: footprint or device is shared with another instance")
    pads = {pin: (data["centerX"], data["centerY"], data["hole"]["width"])
            for pin, data in footprint_pads(records, footprint).items()}
    if pads != {"1": (0, 0, 29.52756), "2": (78.74016, 0, 29.52756)}:
        raise ValueError(f"{path}: unexpected J2 pad coordinates or hole diameters")
    # JST PH datasheet pp. 1, 3. Keep the verified copper and pad IDs. Draw the
    # 5.9 x 7.6 mm body and indicate its open side and pin 1 on the silk.
    shapes = {
        3: [([(-2.06, 6.25), (-2.06, -1.46), (4.06, -1.46), (4.06, 6.25)], 0.12),
            ([(-0.6, -1.85), (0.6, -1.85)], 0.12)],
        76: [([(-2.45, -1.85), (4.45, -1.85), (4.45, 6.75),
               (-2.45, 6.75), (-2.45, -1.85)], 0.05)],
        9: [([(-1.95, -1.35), (3.95, -1.35), (3.95, 6.25),
              (-1.95, 6.25), (-1.95, -1.35)], 0.10)],
    }
    shape_counts = dict.fromkeys(shapes, 0)
    output = []
    for doc, header, body, original in records:
        if header is None or body is None:
            output.append(original)
            continue
        kind = header["type"]
        changed = True
        if doc["uuid"] == footprint and kind == "META":
            body["title"] = NEW_FOOTPRINT
        elif doc["uuid"] == footprint and kind == "ATTR" and body["key"] == "Name":
            body["value"] = NEW_FOOTPRINT
        elif doc["uuid"] == footprint and kind == "POLY":
            layer = body["layerId"]
            index = shape_counts[layer]
            if index >= len(shapes[layer]):
                continue
            points, width = shapes[layer][index]
            body.update(path=native_path(points), width=round(width / 0.0254, 5))
            shape_counts[layer] += 1
        elif doc["uuid"] == device and kind == "META":
            body["attributes"].update({"Value": NEW_VALUE, "Manufacturer Part": NEW_MPN})
        elif doc["docType"] in {"SCH_PAGE", "PCB"} and kind == "ATTR" and body["parentId"] == ref_owner:
            revisions = {"Value": (OLD_VALUE, NEW_VALUE), "Manufacturer Part": (EXPECTED_MPN, NEW_MPN)}
            before_after = revisions.get(body["key"])
            changed = before_after is not None
            if changed:
                before, after = before_after
                if body["value"] != before:
                    raise ValueError(f"{path}: original J2 {body['key']} mismatch")
                body["value"] = after
        else:
            changed = False
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        output.append(original.split("||", 1)[0] + "||" + payload + "|\n" if changed else original)
    if shape_counts != {layer: len(items) for layer, items in shapes.items()}:
        raise ValueError(f"{path}: missing native footprint outline records")
    path.write_bytes("".join(output).encode("utf-8"))


def run(output, *, preview=False):
    output = output.resolve()
    if output.is_relative_to(BASELINE.resolve()):
        raise ValueError("输出目录必须在基准工程外")
    output.mkdir(parents=True, exist_ok=False)
    before = baseline_hashes()
    report = {"capturedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
              "passed": False, "sessions": [], "baselineSha256": before}
    try:
        doctor = cli("doctor")
        report["bridgeVersion"] = doctor["bridgeVersion"]
        if not (doctor["connected"] and doctor["versionMatch"]):
            raise RuntimeError("嘉立创EDA未连接或版本不匹配")
        expanded = output / "project"
        shutil.copytree(BASELINE, expanded)
        sch, = expanded.rglob("*.esch2")
        pcb, = expanded.rglob("*.epcb2")
        rewrite_source(sch)
        rewrite_source(pcb)
        report["schematicDisplay"] = {source.name: hide_schematic_metadata(source)
                                      for source in (sch, pcb)}
        report["schematicLayout"] = format_breathe_schematic(sch)
        project = expanded / "Breathe.eprj3"
        report["save"] = run_editor(project, "save", report)
        export(project, output, report)
        if any(hide_schematic_metadata(source, check_only=True) for source in (sch, pcb)):
            raise ValueError("Hidden schematic properties became visible after reopening")
        if preview:
            image = run_editor(project, "schematic-preview", report)
            TOOLS["export_file"](image, output / "Schematic.png")
        checks = read_json(output / "editor-checks.json")
        (_, expected_bom), (_, actual_bom) = bom(BASELINE.parent / "BOM.csv"), bom(output / "BOM.csv")
        expected_bom["J2"] = {"value": NEW_VALUE, "mpn": NEW_MPN, "footprint": NEW_FOOTPRINT}
        report["bomDifferences"] = differences(expected_bom, actual_bom)
        report["bomJ2"] = actual_bom["J2"]
        for filename, is_pcb in (("netlist.json", False), ("pcb-netlist.json", True)):
            actual = netlist_pins(output / filename, pcb=is_pcb)
            expected = netlist_pins(BASELINE.parent / filename, pcb=is_pcb)
            report[filename] = {"pinCount": len(actual), "differences": differences(expected, actual),
                                "J2": {pin: actual[pin] for pin in ("J2.1", "J2.2")}}
        (base_pcb,) = BASELINE.rglob("*.epcb2")
        report["placementAndBoardGeometryUnchanged"] = pcb_contents(base_pcb) == pcb_contents(pcb)
        for revised in (sch, pcb):
            original = BASELINE / revised.relative_to(expanded)
            original_records, revised_records = list(source_records(original)), list(source_records(revised))
            old_id = footprint_id(original_records, OLD_FOOTPRINT)
            new_id = footprint_id(revised_records, NEW_FOOTPRINT)
            if footprint_pads(original_records, old_id) != footprint_pads(revised_records, new_id):
                raise ValueError(f"{revised}: persisted J2 pad geometry differs")
            (assembly_outline,) = [body["path"] for doc, head, body, _ in revised_records
                                   if head and body and head["type"] == "POLY"
                                   and doc["uuid"] == new_id and body["layerId"] == 9]
            if assembly_outline != native_path([(-1.95, -1.35), (3.95, -1.35), (3.95, 6.25),
                                               (-1.95, 6.25), (-1.95, -1.35)]):
                raise ValueError(f"{revised}: persisted J2 assembly outline differs")
        report["j2PadsAndAssemblyOutlineVerified"] = True
        report["ercCount"] = len(checks["erc"])
        report["drc"] = checks["drc"]
        report["gerber"] = gerber(output / "Gerber.zip")
        pcb_j2, = (part for part in checks["footprints"] if part["ref"] == "J2")
        report["pcbFootprint"] = pcb_j2["footprint"]
        report["passed"] = (
            not any(report[key]["differences"] for key in ("netlist.json", "pcb-netlist.json"))
            and not report["bomDifferences"] and report["placementAndBoardGeometryUnchanged"]
            and report["ercCount"] == report["drc"]["totalCount"] == 0
            and report["pcbFootprint"] == NEW_FOOTPRINT
        )
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        report["error"] = str(error)
    finally:
        report["baselineUnchanged"] = before == baseline_hashes()
        report["passed"] = report["passed"] and report["baselineUnchanged"]
        save(output / "result.json", report)
    return report["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the native revision")
    parser.add_argument("--preview", action="store_true", help="Export a schematic PNG from a fresh session")
    args = parser.parse_args()
    output = args.output
    passed = run(output, preview=args.preview)
    print("PASS" if passed else "FAIL", output / "result.json")
    raise SystemExit(0 if passed else 1)
