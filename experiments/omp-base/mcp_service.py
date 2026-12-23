"""Run the standalone Banyu MCP stdio service."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.boardkit.mcp_stdio import main


if __name__ == '__main__':
    main(sys.argv[1:])
