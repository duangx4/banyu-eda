"""Run the J2 polarity and enclosure checks with explicit test fixture inputs."""
import argparse
import csv
import json
from pathlib import Path
import shutil
from uuid import uuid4

from inspect_baseline import j2_pins
from build_native import TOOLS, run_editor, save
from revise_connector import source_records
from verify_native import netlist_pins, read_json


def reverse_pins(sch, pcb):
    sch_records = list(source_records(sch))
    schematic_attrs = [body for doc, head, body, _ in sch_records if head and body
                       and doc["docType"] == "SCH_PAGE" and head["type"] == "ATTR"]
    (j2,) = [attr["parentId"] for attr in schematic_attrs
             if attr["key"] == "Designator" and attr["value"] == "J2"]
    (symbol,) = [attr["value"] for attr in schematic_attrs
                 if attr["parentId"] == j2 and attr["key"] == "Symbol"]
    if [attr["parentId"] for attr in schematic_attrs
            if attr["key"] == "Symbol" and attr["value"] == symbol] != [j2]:
        raise ValueError("Unexpected J2 schematic symbol owner")
    clone = uuid4().hex[:16]
    for path, records in ((sch, sch_records), (pcb, list(source_records(pcb)))):
        pcb_owner = None
        if path == pcb:
            (pcb_owner,) = [body["parentId"] for doc, head, body, _ in records
                            if head and body and doc["docType"] == "PCB" and head["type"] == "ATTR"
                            and body["key"] == "Designator" and body["value"] == "J2"]
        pins = set()
        pad_nets = set()
        output = []
        for doc, head, body, line in records:
            if head and body:
                kind = head["type"]
                changed = symbol in line
                if doc["uuid"] == symbol and kind == "PIN":
                    pins.add(body["y"])
                    body["y"] = -10 - body["y"]
                    changed = True
                elif doc["uuid"] == symbol and kind == "ATTR" and body.get("key") == "Pin Number":
                    body["y"] = -10 - body["y"]
                    changed = True
                elif pcb_owner and doc["docType"] == "PCB" and kind == "PAD_NET" and json.loads(head["id"])[1] == pcb_owner:
                    net = body["padNet"]
                    pad_nets.add(net)
                    body["padNet"] = {"BAT": "GND", "GND": "BAT"}[net]
                    changed = True
                if changed:
                    line = line.split("||", 1)[0] + "||" + json.dumps(body, separators=(",", ":")) + "|\n"
                    line = line.replace(symbol, clone)
            output.append(line)
        if pins != {0, -10} or (path == pcb and pad_nets != {"BAT", "GND"}):
            raise ValueError(f"Unexpected J2 endpoints in {path}")
        path.write_bytes("".join(output).encode("utf-8"))


def polarity(directory, expected):
    schematic = j2_pins(directory / "netlist.json")
    pcb = j2_pins(directory / "pcb-netlist.json", pcb=True)
    rows = [{"pad": pad, "expected": expected.get(pad), "schematic": schematic.get(pad),
             "pcb": pcb.get(pad)} for pad in sorted(expected.keys() | schematic.keys() | pcb.keys())]
    mismatches = [row for row in rows if row["expected"] != row["schematic"] or row["expected"] != row["pcb"]]
    with (directory / "pins.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("pad", "expected", "schematic", "pcb"))
        writer.writeheader()
        writer.writerows(rows)
    return mismatches


def check_wall(box, wall, required):
    # The fixture wall spans the entire envelope in X and Z, starting at Y.
    signed_gap = round(wall["startsAtYmm"] - box["max"][1], 6)
    result = {"wall": wall["name"], "signedGapMm": signed_gap, "requiredGapMm": required}
    if signed_gap < 0:
        result["intrusionMm"] = -signed_gap
        result["intersectionMm"] = {"min": [box["min"][0], wall["startsAtYmm"], box["min"][2]],
                                    "max": box["max"]}
    return {**result, "accepted": signed_gap >= required}


def run(revision, output):
    if not read_json(revision / "result.json")["passed"]:
        raise ValueError("Fixture requires a verified native revision")
    output.mkdir(parents=True, exist_ok=False)
    fixture_path = Path(__file__).with_name("verification-fixture.json")
    shutil.copyfile(fixture_path, output / "fixture.json")
    fixture = read_json(fixture_path)
    expected = fixture["expectedNetworks"]
    source = revision / "project"
    report = {"scope": fixture["scope"], "sessions": []}
    for condition, wall in fixture["walls"].items():
        directory = output / condition
        target = directory / "project"
        shutil.copytree(source, target)
        if condition == "reversed-polarity":
            sch, = target.rglob("*.esch2")
            pcb, = target.rglob("*.epcb2")
            reverse_pins(sch, pcb)
            project = target / "Breathe.eprj3"
            run_editor(project, "save", report)
            actual = run_editor(project, "inspect", report)
            for key, name in (("netlist", "netlist.json"), ("pcbNetlist", "pcb-netlist.json")):
                TOOLS["export_file"](actual[key], directory / name)
            save(directory / "editor-checks.json", {"erc": actual["erc"], "drc": actual["drc"]})
            for name, is_pcb in (("netlist.json", False), ("pcb-netlist.json", True)):
                original = netlist_pins(revision / name, pcb=is_pcb)
                reversed_board = netlist_pins(directory / name, pcb=is_pcb)
                if {pin for pin in original.keys() | reversed_board.keys()
                        if original.get(pin) != reversed_board.get(pin)} != expected.keys():
                    raise ValueError(f"{name}: changes are not limited to the two J2 pins")
        else:
            for name in ("netlist.json", "pcb-netlist.json", "BOM.csv"):
                shutil.copyfile(revision / name, directory / name)
        mismatches = polarity(directory, expected)
        clearance = check_wall(fixture["insertionEnvelopeMm"], wall, fixture["minimumGapMm"])
        result = {"accepted": not mismatches and clearance["accepted"],
                  "polarityMismatches": mismatches, "clearance": clearance}
        save(directory / "result.json", result)
        report[condition] = result
    reversed_case = report["reversed-polarity"]
    interference = report["enclosure-interference"]
    report["passed"] = (
        report["positive"]["accepted"] and not reversed_case["accepted"]
        and reversed_case["clearance"]["accepted"] and len(reversed_case["polarityMismatches"]) == 2
        and all(row["schematic"] == row["pcb"] and row["pcb"] != row["expected"]
                for row in reversed_case["polarityMismatches"])
        and not interference["accepted"] and not interference["polarityMismatches"]
        and interference["clearance"].get("intrusionMm") == 1.0
        and interference["clearance"].get("intersectionMm") == {
            "min": [-1.95, 12.25, 0.0], "max": [3.95, 13.25, 4.8]
        }
    )
    save(output / "result.json", report)
    return report["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", type=Path, help="Output of revise_connector.py")
    parser.add_argument("output", type=Path, help="New directory for the three fixture cases")
    args = parser.parse_args()
    passed = run(args.revision.resolve(), args.output.resolve())
    print("PASS" if passed else "FAIL", args.output / "result.json")
    raise SystemExit(0 if passed else 1)
