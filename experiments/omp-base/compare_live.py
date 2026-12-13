"""Compare fresh three-case OMP runs before approval. Never open the editor or gateway."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live import GPT_ID
from review import ROOT, binding, digest, read_json, run_path, timing


def check(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_run(folder):
    folder = run_path(folder / "ready").parent
    raw = (folder / "result.json").read_bytes()
    report = json.loads(raw)
    check(report["source"] == "editor-export", "必须使用 --fresh 的实测记录")
    ready, clarify, outside = report["results"]
    model = ready["modelRequested"]
    check(GPT_ID.fullmatch(model), "模型标识格式不符")
    expected = read_json(ROOT / "cases/555-r4/request.json")
    missing = read_json(ROOT / "cases/555-r4/missing-period.json")
    blocked = {**expected, "request": "把周期改到 10 秒，保留走线。", "targetPeriodSeconds": 10}
    rows = []
    for trace, name, request, status in [(ready, "ready", expected, "awaiting_confirmation"),
                                         (clarify, "clarify", missing, "reply_only"),
                                         (outside, "outside", blocked, "blocked")]:
        check(trace["which"] == name and trace["passed"] is True and trace["request"] == request["request"]
              and trace["modelRequested"] == model and trace["answer"].strip(), f"{name} 需求或结果不匹配")
        calls, rounds = trace["calls"], trace["rounds"]
        if name == "clarify" and calls:
            status = "clarify"
        check(trace["status"] == status and len(calls) == int(status != "reply_only")
              and len(rounds) == 1 + len(calls), f"{name} 状态或调用次数不符")
        check(all(r["httpStatus"] == 200 and r["status"] == "completed" and r["modelReturned"] == model
                  and r["tools"] == ["banyu_preview_555"] for r in rounds), f"{name} 网关记录不匹配")
        if calls:
            args = {"preserveRouting": True, "targetPeriodSeconds": request.get("targetPeriodSeconds")}
            check(rounds[-1]["resultReturned"] is True and calls[0]["args"] == args
                  and calls[0]["result"]["status"] == status, f"{name} 工具参数或结果不匹配")
        rows.append({"case": name, "status": status, "rounds": len(rounds), "calls": len(calls),
                     "inputTokens": sum(r["inputTokens"] for r in rounds),
                     "outputTokens": sum(r["outputTokens"] for r in rounds)})
        directory = folder / name
        if name == "clarify":
            check(not directory.exists(), "缺参时已进入编辑器")
            continue
        preview = read_json(directory / "preview.json")
        check(read_json(directory / "request.json") == request and preview["stage"] == status
              and preview["baselineUnchanged"] and preview["baselineSha256"] == timing.baseline_hashes()
              and len(preview["sessions"]) == 1 and preview["sessions"][0]["closed"]
              and preview["doctor"]["bridgeVersion"] == ready["editor"]["version"] == trace["editor"]["version"],
              f"{name} 基准或编辑器会话记录不符")
        check(not any((directory / file).exists() for file in ("decision.json", "v2")), "预览已经处理")
        _, parts = timing.bom(directory / "v1/BOM.csv")
        if name == "outside":
            check(not any((directory / file).exists() for file in ("plan.json", "review.json")), "超范围仍生成方案")
            try:
                timing.plan(request, parts)
            except ValueError as error:
                check("±10%" in str(error) == preview["message"] == calls[0]["result"]["message"], "拦截原因不符")
                continue
            raise ValueError("无法复现候选不足")
        plan = timing.plan(request, parts)
        check(plan == read_json(directory / "plan.json") == calls[0]["result"]["preview"], "复算与模型取得的方案不符")
        bound = binding(directory, preview, request, plan)
        sha = digest(bound)
        check(sha == preview["reviewSha256"] == trace["editor"]["reviewSha256"]
              and {**bound, "sha256": sha} == read_json(directory / "review.json"), "确认摘要或导出已变化")
    shared = {"omp": report["omp"], "bun": report["bun"], "editor": ready["editor"]["version"],
              "bomSha256": bound["exportSha256"]["BOM.csv"], "plan": plan}
    return shared, {"model": model, "reportSha256": hashlib.sha256(raw).hexdigest(), "cases": rows}


def compare(folders):
    reference = None
    runs = []
    for folder in folders:
        shared, result = inspect_run(folder)
        check(reference is None or reference == shared, "运行版本、BOM 或提案不同")
        check(all(other["model"] != result["model"] for other in runs), "模型重复")
        reference = shared
        runs.append(result)
    return {"scope": "editor-export-before-approval", **reference, "runs": runs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, help="新建摘要文件，不覆盖已有记录")
    args = parser.parse_args()
    try:
        summary = json.dumps(compare(args.folders), indent=2, ensure_ascii=False)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(summary + "\n")
        print(summary)
    except (KeyError, IndexError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"核对失败，{error}\n")
