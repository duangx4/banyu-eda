"""Run the restricted OMP benchmark with a credential scoped to the existing gateway."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "practice/555-breathing/tools"))
from api_keys import KEY_ENV, read_key

GATEWAY = "https://platform.lantian.pro/v1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("astra", "sol"), required=True)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--case", choices=("ready", "clarify", "outside", "all"))
    inputs.add_argument("--request", help="一条自定义 555 周期需求")
    parser.add_argument("--fresh", action="store_true", help="从嘉立创工程副本重新导出 BOM")
    parser.add_argument("--bun", default="bun")
    args = parser.parse_args()
    if args.request is not None and not args.request.strip():
        parser.error("请提供非空需求")
    case = "custom" if args.request else (args.case or "all")
    env = os.environ.copy()
    key = env.pop(KEY_ENV, "").strip() or (read_key(GATEWAY) if os.name == "nt" else None)
    if not key:
        parser.error("请先按模型工作单配置网关凭据")
    env["BANYU_PYTHON"] = sys.executable
    # Never put the gateway credential in argv, the SDK profile or child environments.
    result = subprocess.run([args.bun, "--no-env-file", "--no-install", str(HERE / "live.mjs"),
                             args.model, case, "fresh" if args.fresh else "archive"],
                            input=json.dumps({"key": key, "request": args.request}).encode("ascii"), env=env,
                            timeout=900 if case == "all" else 320)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
