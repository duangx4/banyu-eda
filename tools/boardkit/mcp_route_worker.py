"""Run the CPU-bound router outside the Windows MCP stdio event loop."""
import json
from pathlib import Path
import sys


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tools.boardkit.router import Router, optimize_routes
    design, placement = json.load(sys.stdin)
    route = Router(design, placement).route()
    json.dump(optimize_routes(design, placement, route), sys.stdout, allow_nan=False)
