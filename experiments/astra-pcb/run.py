"""Rebuild and route one placement using the existing V1 board pipeline."""
import argparse
from collections import Counter
import math
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from task import PRACTICE, generate, save, read
from layout import FIXED, MOVABLE, TASK, box, inside, issues, metrics, overlap, parse, refine

sys.path.insert(0, str(PRACTICE / 'pcb'))
import build_board as builder
import check_board as checker
import pcbnew as pcb


def bounds(item):
    b = item.GetBoundingBox()
    return tuple(map(pcb.ToMM, (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom())))


def label_board(board, positions):
    # Reserve the existing legends and the fixed interface references.
    obstacles = [box(r, p) for r,p in positions.items()]
    obstacles += [bounds(d) for d in board.GetDrawings() if d.GetLayer() == pcb.F_SilkS]
    obstacles += [bounds(board.FindFootprintByReference(r).Reference()) for r in FIXED]
    for r in MOVABLE:
        field = board.FindFootprintByReference(r).Reference()
        x,y,_ = positions[r]
        for dx,dy in LABEL_OFFSETS:
            field.SetPosition(builder.xy(x+dx,y+dy))
            rect = bounds(field)
            if inside((rect[0]-.4,rect[1]-.4,rect[2]+.4,rect[3]+.4)) and not any(
                    overlap(rect, b, .28) for b in obstacles):
                obstacles.append(rect)
                break
        else:
            raise RuntimeError(f'No room for silk: {r}')
    return board


LABEL_OFFSETS = sorted(((x/4,y/4) for x in range(-32,33) for y in range(-32,33)),
                       key=lambda p: math.hypot(*p)+.3*min(map(abs,p)))


def route(output, placement):
    positions = FIXED | placement
    plans = {r:tuple(pos) + (builder.PLACEMENT[r][3:] if r in FIXED else (0,0))
             for r,pos in positions.items()}
    populate = builder.populate
    router = os.environ.get('FREEROUTING_CLI') or str(Path(os.environ['LOCALAPPDATA']) /
                      'competition-workbench/freerouting-2.6.0/freerouting-cli.exe')
    with patch.object(builder, 'PLACEMENT', plans), patch.object(builder, 'populate',
            lambda parts: label_board(populate(parts), positions)), patch.object(sys, 'argv',
            ['build_board.py',str(output),'--router',router]):
        builder.main()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--answer', type=Path, help='JSON string as saved by ask.py; absent = original layout')
    parser.add_argument('--refine', action='store_true')
    args = parser.parse_args()
    if generate() != TASK:
        raise RuntimeError('Installed board data differs from recorded task')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    report = dict(passed=False, refined=args.refine, kicad=pcb.GetBuildVersion())
    try:
        p = parse(read(args.answer)) if args.answer else {r:list(builder.PLACEMENT[r][:3]) for r in MOVABLE}
        report['initialIssues'] = issues(p)
        if args.refine:
            p = refine(p)
        report.update(placement=p, issues=issues(p), **metrics(p))
        if report['issues']:
            raise ValueError(report['issues'])
        route(out, p)
        report['board'] = checker.check_revision(out, 'v1')
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        if (out/'v1/drc.json').exists():
            report['violations'] = Counter(v['type'] for v in read(out/'v1/drc.json')['violations'])
        raise
    finally:
        report['elapsed_s'] = round(time.monotonic()-start,3)
        save(out/'result.json', report)
        print(report)


if __name__ == '__main__':
    main()
