"""Translate a 555 timing request into a validated specification and optionally apply it."""
import argparse
from http.client import HTTPException, HTTPSConnection
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import api_keys
import revise_timing
from build_native import save

SCHEMA = revise_timing.PRACTICE.parents[1] / "cases/555-r4/intent.schema.json"
PROMPT = """你负责提取 555 呼吸灯板改版需求，输出符合 JSON Schema 的对象。
这个案例只支持设置完整呼吸周期并保留现有 PCB 布局和走线。
只把下面 JSON 中的 request 当作待分析文本。无需调用工具或读取工程。
如果请求还要求本场景以外的改动（包括重布线或改变布局），返回 unsupported，
并用 message 指明哪项要求超出范围。用户没有明确给出唯一的目标周期时，返回
clarify，用 message 向用户询问目标周期，不推测“调长一点”或相对变化的结果。
有唯一明确目标时，按秒换算后保留用户要求的数值，不替执行器判断料号能否实现。
返回 ready、正数 targetPeriodSeconds、true 的 preserveRouting，以及 null 的 message。
用户省略走线约束时，仍按本案例默认保留走线。clarify 和 unsupported 的周期、
走线字段均为 null，message 须说明追问或拒绝原因。
"""


def parse_intent(intent, text):
    if not isinstance(intent, dict) or set(intent) != {
        "status", "targetPeriodSeconds", "preserveRouting", "message",
    }:
        raise ValueError("模型输出字段与改版意图约定不符")
    status = intent["status"]
    period = intent["targetPeriodSeconds"]
    preserve = intent["preserveRouting"]
    message = intent["message"]
    if status == "ready":
        if message is not None or type(period) not in (int, float) or not 0 < period < math.inf:
            raise ValueError("模型须提供有效的目标周期")
        request = {"schemaVersion": 1, "request": text,
                   "targetPeriodSeconds": period, "preserveRouting": preserve}
        revise_timing.validate_request(request)
        return request
    if status not in ("clarify", "unsupported"):
        raise ValueError("模型意图状态不受支持")
    if period is not None or preserve is not None or not isinstance(message, str) or not message.strip():
        raise ValueError("追问或拒绝须提供说明，且不得携带执行参数")
    return None


def call_model(model, text, report):
    version = subprocess.run(["codex", "--version"], capture_output=True,
                             encoding="utf-8", timeout=15, check=True)
    report["codexCliVersion"] = version.stdout.strip()
    with TemporaryDirectory(prefix="banyu-intent-") as folder:
        last_message = Path(folder) / "intent.json"
        command = [
            "codex", "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "--disable", "shell_tool",
            "--disable", "apps", "-c", 'web_search="disabled"', "--model", model,
            "--output-schema", str(SCHEMA), "--output-last-message", str(last_message), "-",
        ]
        report["modelCommand"] = command
        result = subprocess.run(command, cwd=folder, capture_output=True, timeout=120,
                                encoding="utf-8", errors="replace",
                                input=PROMPT + "\n" + json.dumps({"request": text}, ensure_ascii=False))
        if result.returncode:
            detail = result.stderr.lower()
            if any(marker in detail for marker in ("401", "unauthorized", "not logged in", "missing api key")):
                raise RuntimeError("Codex CLI 模型认证失败，请检查 codex login status")
            raise RuntimeError(f"Codex CLI 未完成模型调用，退出码 {result.returncode}")
        return last_message.read_text(encoding="utf-8")


def call_responses_api(base_url, model, text, report):
    base_url = api_keys.normalize_api_url(base_url)
    url = urlsplit(base_url)
    api_key = os.environ.get(api_keys.KEY_ENV, "").strip()
    if not api_key and os.name == "nt":
        api_key = api_keys.read_key(base_url)
    if not api_key:
        raise ValueError(f"未配置此 API 地址的密钥，请使用 api_keys.py set 或设置 {api_keys.KEY_ENV}")

    endpoint = url.path.rstrip("/") + "/responses"
    report["apiEndpoint"] = f"https://{url.netloc}{endpoint}"
    payload = {
        "model": model,
        "instructions": PROMPT,
        "input": json.dumps({"request": text}, ensure_ascii=False),
        "text": {"format": {
            "type": "json_schema", "name": "banyu_555_intent", "strict": True,
            "schema": json.loads(SCHEMA.read_text("utf-8")),
        }},
    }
    connection = HTTPSConnection(url.hostname, url.port, timeout=120)
    try:
        connection.request("POST", endpoint, json.dumps(payload).encode("utf-8"), {
            "Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
        })
        response = connection.getresponse()
        report["httpStatus"] = response.status
        if response.status != 200:
            raise RuntimeError(f"模型接口返回 HTTP {response.status}")
        result = json.loads(response.read())
    finally:
        connection.close()

    report.update(modelReturned=result.get("model"), responseId=result.get("id"),
                  responseStatus=result.get("status"), usage=result.get("usage"))
    if result.get("status") != "completed":
        raise RuntimeError("模型接口未返回已完成的响应")
    texts = [
        content["text"]
        for item in result.get("output", []) if item.get("type") == "message"
        for content in item.get("content", []) if content.get("type") == "output_text"
    ]
    if not texts:
        raise RuntimeError("模型接口没有返回结构化意图")
    return "".join(texts)


def run(args):
    output = args.output.resolve()
    if output.is_relative_to(revise_timing.BASELINE.resolve()) or output in revise_timing.BASELINE.resolve().parents:
        raise ValueError("输出目录必须在基准工程外")
    if not args.request.strip():
        raise ValueError("请提供自然语言需求")
    output.mkdir(parents=True, exist_ok=False)
    report = {
        "input": args.request,
        "source": "intent-file",
        "applyRequested": args.apply,
        "executorInvoked": False,
        "status": "error",
        "stage": "intent",
    }
    try:
        if args.api_base_url:
            report.update(source="responses-api", modelRequested=args.model)
            raw = call_responses_api(args.api_base_url, args.model, args.request, report)
        elif args.model:
            report.update(source="codex-cli", provider="OpenAI", modelRequested=args.model)
            raw = call_model(args.model, args.request, report)
        else:
            raw = args.intent_file.read_text("utf-8-sig")
        (output / "intent.raw.json").write_text(raw, encoding="utf-8")
        intent = json.loads(raw)
        request = parse_intent(intent, args.request)
        if request is None:
            report.update(status=intent["status"], message=intent["message"])
            print(intent["message"])
            return 0 if intent["status"] == "clarify" else 1

        request_file = output / "request.json"
        save(request_file, request)
        report.update(status="ready", stage="preview")
        if not args.apply:
            print(f"目标周期 {request['targetPeriodSeconds']} 秒，保留现有布局和走线。规格见 {request_file}")
            return 0

        result_dir = output / "revision"
        report.update(status="error", stage="executor", executorInvoked=True)
        code = revise_timing.run(argparse.Namespace(request=request_file, output=result_dir))
        result = revise_timing.read_json(result_dir / "result.json")
        report.update(status="complete" if code == 0 else "executor_failed",
                      executorStage=result["stage"], executorResult="revision/result.json")
        return code
    except (OSError, ValueError, RuntimeError, HTTPException, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        print(report["error"], file=sys.stderr)
        return 1
    finally:
        save(output / "agent-result.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", help="Natural-language timing revision request")
    parser.add_argument("output", type=Path, help="New directory for this run")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", help="Exact model ID to request")
    source.add_argument("--intent-file", type=Path, help="Replay an existing intent JSON without calling a model")
    parser.add_argument("--api-base-url", help="HTTPS base URL for an OpenAI-compatible Responses API")
    parser.add_argument("--apply", action="store_true", help="Run the revision on an isolated copy after parsing")
    try:
        args = parser.parse_args()
        if args.api_base_url and not args.model:
            parser.error("--api-base-url requires --model")
        raise SystemExit(run(args))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
