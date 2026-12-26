"""Index existing delivery evidence. No EDA, report generation or project writes."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.banyu.verification.manifest import build_manifest
from src.banyu.workspace.project import checked_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('delivery', type=Path)
    directory = checked_path(parser.parse_args().delivery)
    data = build_manifest(directory)
    with (directory / 'manifest.json').open('x', encoding='utf8', newline='\n') as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write('\n')
