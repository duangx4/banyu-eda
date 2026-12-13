"""Exercise the confirmation path on a newly created OMP mock fixture only."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from review import ROOT, decide, read_json, run_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bun", default="bun")
    args = parser.parse_args()
    env = dict(os.environ, BANYU_PYTHON=sys.executable)
    env.pop("BANYU_MODEL_API_KEY", None)
    result = subprocess.run([args.bun, "--no-env-file", "--no-install", str(HERE / "probe.mjs"), "--fresh"],
                            env=env, stdout=subprocess.PIPE, encoding="utf-8", check=True, timeout=420)
    probe = json.loads(result.stdout)
    directory = run_path(Path(probe["run"]) / "awaiting_confirmation")
    ready = probe["results"][0]
    review = read_json(directory / "review.json")
    if (probe["provider"] != "mock" or probe["source"] != "editor-export"
            or review["request"] != read_json(ROOT / "cases/555-r4/request.json")
            or review["plan"] != ready["preview"] or review["sha256"] != ready["editor"]["reviewSha256"]):
        raise ValueError("回放仅允许当前模拟会话产生的标准 4 秒方案")
    report = decide(directory, review["sha256"], approve=True, source="fixture")
    if not report["passed"]:
        raise RuntimeError(report["error"])
    try:
        decide(directory, review["sha256"], approve=True, source="fixture")
    except FileExistsError:
        print("PASS: repeated approval refused", directory / "result.json")
    else:
        raise RuntimeError("重复确认未拦截")


if __name__ == "__main__":
    main()
