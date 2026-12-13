"""Run the first Banyu timing revision against the checked-in 555 baseline."""
import argparse
import hashlib
import math
from pathlib import Path
import shutil
import subprocess
import sys

from build_native import PRACTICE, SPEC, cli, export, run_editor, save
from verify_native import bom, read_json, verify

BASELINE = PRACTICE / "native-checked/v1/Breathe"
PERIOD_TOLERANCE = 0.10
REQUEST_FIELDS = {"request", "targetPeriodSeconds", "preserveRouting", "schemaVersion"}


def validate_request(request):
    if not isinstance(request, dict):
        raise ValueError("改版规格须为 JSON 对象")
    missing = sorted(REQUEST_FIELDS - request.keys())
    if missing:
        raise ValueError(f"请补充改版需求字段 {', '.join(missing)}")
    unknown = sorted(request.keys() - REQUEST_FIELDS)
    if unknown:
        raise ValueError(f"规格包含未支持字段 {', '.join(unknown)}")
    period = request["targetPeriodSeconds"]
    if type(request["schemaVersion"]) is not int or request["schemaVersion"] != 1:
        raise ValueError("仅支持 schemaVersion 1")
    if not isinstance(request["request"], str) or not request["request"].strip():
        raise ValueError("请提供原始需求文本")
    if type(period) not in (int, float) or not (0 < period < math.inf):
        raise ValueError("目标周期须为有限正数，单位为秒")
    if request["preserveRouting"] is not True:
        raise ValueError("此用例要求保留现有 PCB 布局和走线")


def file_hashes(directory):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


def baseline_hashes():
    return file_hashes(BASELINE)


def plan(request, parts):
    capacitor = parts["C3"]["value"]
    if capacitor != SPEC["parts"]["C3"]["value"] or not capacitor.endswith("u"):
        raise ValueError("C3 与已验证的 555 基准不符，需确认实际定时电容")
    capacitance = float(capacitor[:-1]) * 1e-6
    resistor = parts["R4"]
    if resistor["value"] != SPEC["parts"]["R4"]["value"]:
        raise ValueError("R4 与已验证的 555 基准不符")
    candidate = SPEC["v2"].copy()
    nominal_ohms = float(candidate["value"].removesuffix("M")) * 1e6
    factor = 2 * math.log(2) * capacitance
    target = request["targetPeriodSeconds"]
    predicted = factor * nominal_ohms
    relative_error = abs(predicted - target) / target
    if relative_error > PERIOD_TOLERANCE:
        raise ValueError("现有已核验料号无法满足目标周期的 ±10% 范围，请补充候选料号")
    return {
        "formula": "T = 2 * ln(2) * R4 * C3",
        "capacitanceFarads": capacitance,
        "targetResistanceOhms": target / factor,
        "selectedResistanceOhms": nominal_ohms,
        "predictedPeriodSeconds": predicted,
        "relativePeriodError": relative_error,
        "maxRelativePeriodError": PERIOD_TOLERANCE,
        "change": {**candidate, "previousValue": resistor["value"],
                   "timingCapacitorValue": capacitor},
    }


def check_readback(directory, change):
    expected = change["value"], change["mpn"]
    for filename in ("netlist.json", "pcb-netlist.json"):
        parts = [c["props"] for c in read_json(directory / filename)["components"].values()
                 if c["props"]["Designator"] == change["ref"]]
        if len(parts) != 1 or (parts[0]["Value"], parts[0]["Manufacturer Part"]) != expected:
            raise ValueError(f"{filename} 的 {change['ref']} 阻值或料号与改版计划不符")


def read_baseline(output, report):
    report["stage"] = "read_baseline"
    report["doctor"] = cli("doctor")
    if not (report["doctor"]["connected"] and report["doctor"]["versionMatch"]):
        raise RuntimeError("请启动版本匹配的嘉立创EDA专业版")
    baseline = output / "v1"
    baseline.mkdir()
    source_copy = baseline / BASELINE.name
    shutil.copytree(BASELINE, source_copy)
    if file_hashes(source_copy) != report["baselineSha256"]:
        raise ValueError("基准副本与读取前的工程不符")
    export(source_copy / "Breathe.eprj3", baseline, report)
    _, parts = bom(baseline / "BOM.csv")
    expected = {ref: {key: part[key] for key in ("value", "mpn", "footprint")}
                for ref, part in SPEC["parts"].items()}
    if parts != expected:
        raise ValueError("新导出的 BOM 与已验证的 555 基准不符")
    return parts


def apply_and_verify(output, revision, report):
    report["stage"] = "apply"
    revised = output / "v2"
    revised.mkdir()
    target_copy = revised / BASELINE.name
    shutil.copytree(output / "v1" / BASELINE.name, target_copy)
    if file_hashes(target_copy) != report["baselineSha256"] or baseline_hashes() != report["baselineSha256"]:
        raise ValueError("写入前的副本或原始基准已变更")
    target = target_copy / "Breathe.eprj3"
    change = revision["change"]
    report["write"] = run_editor(target, "revise", report, change=change)
    report["stage"] = "reopen_and_verify"
    export(target, revised, report)
    if (len(report["sessions"]) != 3 or len({entry["sessionId"] for entry in report["sessions"]}) != 3
            or not all(entry["closed"] for entry in report["sessions"])):
        raise RuntimeError("基准检查、改版及保存重开应使用三个独立会话")
    verification = verify(output, change)
    save(output / "verification.json", verification)
    if not verification["passed"]:
        raise RuntimeError(f"独立验收失败 {verification['errors']}")
    check_readback(revised, change)
    report["stage"] = "complete"
    report["passed"] = True


def run(arguments):
    output = arguments.output.resolve()
    if output.is_relative_to(BASELINE.resolve()):
        raise ValueError("输出目录必须在基准工程外")
    output.mkdir(parents=True, exist_ok=False)
    report = {"passed": False, "stage": "validate_request", "sessions": [],
              "command": ["python", "-B", "-X", "utf8", *sys.argv]}
    before = None
    try:
        request = read_json(arguments.request)
        save(output / "request.json", request)
        validate_request(request)

        before = baseline_hashes()
        report["baselineSha256"] = before
        parts = read_baseline(output, report)
        report["stage"] = "plan"
        revision = plan(request, parts)
        save(output / "plan.json", revision)
        apply_and_verify(output, revision, report)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
    finally:
        if before is not None:
            report["baselineUnchanged"] = before == baseline_hashes()
            if not report["baselineUnchanged"]:
                report.update(passed=False, stage="baseline_integrity", error="基准工程文件已发生变化")
        save(output / "result.json", report)
    print("PASS" if report["passed"] else "FAIL", output / "result.json")
    if not report["passed"]:
        print(report["error"], file=sys.stderr)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path, help="JSON request specification")
    parser.add_argument("output", type=Path, help="New directory for this run")
    raise SystemExit(run(parser.parse_args()))
