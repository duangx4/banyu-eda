"""Preview the 555 BOM from an archive or a host-selected fresh export."""
import json
from pathlib import Path
import sys

BOARD = Path(__file__).resolve().parents[2] / "practice/555-breathing"
sys.path.insert(0, str(BOARD / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from review import prepare
from revise_timing import plan, validate_request
from verify_native import bom


def preview(request, directory=None):
    if request.get("targetPeriodSeconds") is None:
        return {"status": "clarify", "message": "一个完整的呼吸周期要调到多少秒？"}
    if directory is not None:
        return prepare(request, directory)
    validate_request(request)
    _, parts = bom(BOARD / "native-checked/v1/BOM.csv")
    try:
        proposal = plan(request, parts)
    except ValueError as error:
        return {"status": "blocked", "message": str(error)}
    return {"status": "awaiting_confirmation", "preview": proposal}


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    print(json.dumps(preview(json.load(sys.stdin), directory), allow_nan=False))
