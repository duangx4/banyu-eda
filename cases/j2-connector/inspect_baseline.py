"""Capture J2's baseline from a fresh export of a native project copy."""
import argparse
from datetime import datetime
from pathlib import Path
import shutil
import sys

CASE = Path(__file__).resolve().parent
sys.path.insert(0, str(CASE.parents[1] / "practice/555-breathing/tools"))

from build_native import cli, export, save
from revise_timing import BASELINE, baseline_hashes
from verify_native import bom, netlist_pins, pcb_contents, read_json

EXPECTED_PINS = {"J2.1": "BAT", "J2.2": "GND"}
EXPECTED_MPN = "B2B-PH-K-S(LF)(SN)"


def j2_pins(path, *, pcb=False):
    return {pin: net for pin, net in netlist_pins(path, pcb=pcb).items() if pin.startswith("J2.")}


def capture(output):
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
        copied = output / BASELINE.name
        shutil.copytree(BASELINE, copied)
        export(copied / "Breathe.eprj3", output, report)
        _, parts = bom(output / "BOM.csv")
        placement, geometry = pcb_contents(copied / "pcb/Breathe.epcb2")
        checks = read_json(output / "editor-checks.json")
        report.update(
            bom=parts["J2"],
            schematicPins=j2_pins(output / "netlist.json"),
            pcbPins=j2_pins(output / "pcb-netlist.json", pcb=True),
            placementMil=placement["J2"],
            boardOutlineMil=[shape for kind, shape in geometry if kind == "BOARD_OUTLINE"],
            ercCount=len(checks["erc"]),
            drcCount=checks["drc"]["totalCount"],
        )
        if report["schematicPins"] != EXPECTED_PINS or report["pcbPins"] != EXPECTED_PINS:
            raise ValueError("J2 原理图或 PCB 的脚位网络与基准不符")
        if report["bom"]["mpn"] != EXPECTED_MPN or len(report["boardOutlineMil"]) != 1:
            raise ValueError("J2 BOM 料号或 PCB 板框与基准不符")
        report["passed"] = report["ercCount"] == report["drcCount"] == 0
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        report["error"] = str(error)
    finally:
        report["baselineUnchanged"] = before == baseline_hashes()
        report["passed"] = report["passed"] and report["baselineUnchanged"]
        save(output / "j2-baseline.json", report)
    return report["passed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the baseline export")
    args = parser.parse_args()
    passed = capture(args.output)
    print("PASS" if passed else "FAIL", args.output / "j2-baseline.json")
    raise SystemExit(0 if passed else 1)
