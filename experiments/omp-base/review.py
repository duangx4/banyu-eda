"""Host-only review of one freshly exported 555 project. No model access."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "native-replay"
sys.path.insert(0, str(ROOT / "practice/555-breathing/tools"))

import revise_timing as timing
from build_native import save
from verify_native import bom, canonical, read_json

ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError)


def run_path(directory):
    output = directory.resolve()
    relative = output.relative_to(RUNS.resolve())
    if len(relative.parts) != 2 or not relative.parts[0].startswith("omp-preview-"):
        raise ValueError("请选择本机 OMP 预览目录下的一次任务")
    return output


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def checked_review(output, token, task):
    review = read_json(output / 'review.json')
    if (review.get('task') != task or review.pop('sha256', None) != token or digest(review) != token
            or review['directory'] != output.relative_to(RUNS.resolve()).as_posix()):
        raise ValueError('任务、目录或方案摘要不匹配，请重新预览')
    return review


def claim(output, review, token, approve, source):
    # Claim once before any editor call. A crash or timeout requires a fresh preview.
    decision = dict(runId=review['runId'], reviewSha256=token, source=source,
                    approved=approve, utc=datetime.now(timezone.utc).isoformat())
    with (output / 'decision.json').open('x', encoding='utf-8') as stream:
        json.dump(decision, stream, ensure_ascii=False, indent=2)
    return decision


def binding(output, report, request, proposal):
    return {
        "runId": report["runId"], "directory": output.relative_to(RUNS.resolve()).as_posix(),
        "editorVersion": report["doctor"]["bridgeVersion"], "allowedRefs": ["R4"],
        "baselineSha256": report["baselineSha256"], "exportSha256": timing.file_hashes(output / "v1"),
        "request": request, "plan": proposal,
    }


def prepare(request, directory):
    timing.validate_request(request)
    output = run_path(directory)
    output.mkdir(exist_ok=False)
    report = {"runId": uuid4().hex, "sessions": [], "stage": "read_baseline",
              "baselineSha256": timing.baseline_hashes()}
    try:
        save(output / "request.json", request)
        parts = timing.read_baseline(output, report)
        report["stage"] = "plan"
        try:
            proposal = timing.plan(request, parts)
        except ValueError as error:
            report.update(stage="blocked", message=str(error))
            return {"status": "blocked", "message": str(error)}
        save(output / "plan.json", proposal)
        review = binding(output, report, request, proposal)
        save(output / "review.json", {"sha256": digest(review), **review})
        report.update(stage="awaiting_confirmation", reviewSha256=digest(review))
        return {"status": "awaiting_confirmation", "preview": proposal}
    except ERRORS as error:
        report["error"] = str(error)
        raise
    finally:
        report["baselineUnchanged"] = timing.baseline_hashes() == report["baselineSha256"]
        if not report["baselineUnchanged"]:
            report.update(stage="baseline_integrity", error="基准工程文件已发生变化")
        save(output / "preview.json", report)
        if not report["baselineUnchanged"]:
            raise RuntimeError(report["error"])


def decide(directory, sha256, *, approve, source="local-cli"):
    output = run_path(directory)
    review = checked_review(output, sha256, None)
    report = read_json(output / "preview.json")
    if (report["stage"] != "awaiting_confirmation" or not report["baselineUnchanged"]
            or report["reviewSha256"] != sha256 or review["runId"] != report["runId"]):
        raise ValueError("任务或方案摘要不匹配，请重新预览")
    claim(output, review, sha256, approve, source)
    report.update(stage="revalidate" if approve else "rejected", passed=False)
    try:
        if approve:
            request = read_json(output / "request.json")
            timing.validate_request(request)
            proposal = read_json(output / "plan.json")
            if (digest(binding(output, report, request, proposal)) != sha256
                    or report["baselineSha256"] != timing.baseline_hashes()):
                raise ValueError("需求、基准、导出或方案已变更，请重新预览")
            _, parts = bom(output / "v1/BOM.csv")
            if proposal != timing.plan(request, parts) or proposal["change"]["ref"] != "R4":
                raise ValueError("方案与当前计算结果或允许改动的位号不符")
            doctor = timing.cli("doctor")
            if not (doctor["connected"] and doctor["versionMatch"]
                    and doctor["bridgeVersion"] == review["editorVersion"]):
                raise RuntimeError("嘉立创连接或版本发生变化，请重新预览")
            timing.apply_and_verify(output, proposal, report)
    except ERRORS as error:
        report["error"] = str(error)
    finally:
        report["baselineUnchanged"] = timing.baseline_hashes() == report["baselineSha256"]
        if not report["baselineUnchanged"]:
            report.update(stage="baseline_integrity", passed=False, error="基准工程文件已发生变化")
        save(output / "result.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--confirm", metavar="SHA256")
    action.add_argument("--reject", metavar="SHA256")
    args = parser.parse_args()
    try:
        result = decide(args.directory, args.confirm or args.reject, approve=args.confirm is not None)
    except ERRORS as error:
        parser.exit(1, f"{error}\n")
    print(result["stage"], result.get("error", ""), args.directory / "result.json")
    raise SystemExit(0 if result["passed"] or result["stage"] == "rejected" else 1)
