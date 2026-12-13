"""Read the archived 555 BOM and return a proposal without starting the editor."""
import json
from pathlib import Path
import sys

BOARD = Path(__file__).resolve().parents[2] / "practice/555-breathing"
sys.path.insert(0, str(BOARD / "tools"))

from revise_timing import plan, validate_request
from verify_native import bom


def preview(request):
    if request.get("targetPeriodSeconds") is None:
        return {"status": "clarify", "message": "一个完整的呼吸周期要调到多少秒？"}
    validate_request(request)
    _, parts = bom(BOARD / "native-checked/v1/BOM.csv")
    try:
        proposal = plan(request, parts)
    except ValueError as error:
        return {"status": "blocked", "message": str(error)}
    return {"status": "awaiting_confirmation", "preview": proposal}


if __name__ == "__main__":
    print(json.dumps(preview(json.load(sys.stdin)), allow_nan=False))
