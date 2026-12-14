"""Run the restricted OMP benchmark with a credential scoped to the existing gateway."""
import argparse
from http.client import HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "practice/555-breathing/tools"))
from api_keys import KEY_ENV, read_key

GATEWAY = "https://platform.lantian.pro/v1"
GPT_ID = re.compile(r"gpt-[0-9][a-z0-9._-]{0,59}")
ALIASES = {
    None: {"astra": "gpt-6.2-astra", "sol": "gpt-6.2-sol"},
    "gpt": {"astra": "gpt-6.3-astra", "sol": "gpt-6.2-sol"},
}


def list_models(key):
    # HTTPSConnection never follows a redirect with the account's Authorization header.
    endpoint = urlsplit(GATEWAY)
    connection = HTTPSConnection(endpoint.hostname, timeout=15)
    try:
        connection.request("GET", endpoint.path + "/models",
                           headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"模型目录 HTTP {response.status}")
        body = response.read(1_048_577)
        if len(body) > 1_048_576:
            raise RuntimeError("模型目录响应过大")
        data = json.loads(body)
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise RuntimeError("模型目录格式不符")
        return sorted({item["id"] for item in data["data"] if isinstance(item, dict)
                       and isinstance(item.get("id"), str) and GPT_ID.fullmatch(item["id"])
                       and key not in item["id"]})
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        raise RuntimeError(f"模型目录读取失败 ({type(error).__name__})") from None
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("gpt",), help="只使用独立 GPT 凭据")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--model", help="astra、sol 或 GPT 配置下的完整模型 ID")
    action.add_argument("--list-models", action="store_true", help="只列出网关声明的 GPT 模型")
    inputs = parser.add_mutually_exclusive_group()
    parser.add_argument("--task", choices=("555", "x1", "pcb", "j2"), help="555 周期预览、X1 只读审板、PCB 改版或 J2 侧插预检")
    inputs.add_argument("--case", help="555 用 ready/clarify/outside，X1 用 b/c2/compare/clarify，PCB 用 c22/bypass/sdio/clarify，J2 用 ready/reversed/interference/clarify，默认 all")
    inputs.add_argument("--request", help="一条自定义需求，原文会发往网关")
    parser.add_argument('--from-task', type=Path, help='本机已验收 PCB 任务目录，仅用于单条候选复核或改版需求')
    parser.add_argument("--fresh", action="store_true", help="从嘉立创工程副本重新导出 BOM")
    parser.add_argument("--bun", default="bun")
    args = parser.parse_args()
    if args.list_models and (args.task or args.fresh or args.case or args.request is not None):
        parser.error("查询模型目录时不能指定工程或需求")
    task = args.task or '555'
    if args.from_task and (task not in ('x1', 'pcb') or not args.request):
        parser.error('--from-task 仅用于 x1、pcb 的 --request')
    if task != '555' and args.fresh:
        parser.error('只读取冻结归档，不支持 --fresh')
    cases = (json.loads((HERE / f'{task}_cases.json').read_bytes()) if task != '555'
             else ('ready', 'clarify', 'outside'))
    if args.case is not None and args.case not in (*cases, 'all'):
        parser.error(f'{task} 工况应为 {", ".join(cases)} 或 all')
    aliases = ALIASES[args.profile]
    if args.model is not None and args.model not in aliases:
        if not args.profile or not GPT_ID.fullmatch(args.model):
            parser.error("请选择 astra 或 sol，或用 --profile gpt 指定 GPT 模型 ID")
    if args.request is not None and not args.request.strip():
        parser.error("请提供非空需求")
    case = "custom" if args.request else (args.case or "all")
    env = os.environ.copy()
    default_key = env.pop(KEY_ENV, "").strip()
    key = None if args.profile else default_key
    if not key and os.name == "nt":
        key = read_key(GATEWAY, profile=args.profile)
    if not key:
        parser.error("未保存独立 GPT 凭据" if args.profile else "请先按模型工作单配置网关凭据")
    if key in (args.request or "") or key in (args.model or ""):
        parser.error("模型或需求中包含密钥，请移除")
    if args.list_models:
        try:
            models = list_models(key)
        except RuntimeError as error:
            parser.exit(1, f"{error}\n")
        print(json.dumps({"profile": args.profile or "default", "models": models}))
        return 0
    env["BANYU_PYTHON"] = sys.executable
    # Never put the gateway credential in argv, the SDK profile or child environments.
    result = subprocess.run([args.bun, "--no-env-file", "--no-install", str(HERE / "live.mjs"),
                             aliases.get(args.model, args.model), case, "fresh" if args.fresh else "archive"],
                            input=json.dumps({"key": key, "request": args.request, "task": task,
                                              "profile": args.profile or "default",
                                              "fromTask": str(args.from_task.resolve()) if args.from_task else None}).encode("ascii"), env=env,
                            timeout=900 if case == "all" else 320)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
