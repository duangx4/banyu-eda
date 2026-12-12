"""Generate a placement-only problem from the schematic and installed footprints."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PRACTICE = ROOT / 'practice/555-breathing'
EVIDENCE = ROOT / 'evidence/astra-pcb'
FIXED = ('J1', 'J2', 'SW1')


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def generate():
    sys.path.insert(0, str(PRACTICE / 'pcb'))
    import build_board as src
    import pcbnew as pcb
    design = read(src.PARTS)['parts']
    board = src.populate(design)
    parts = {}
    for f in board.GetFootprints():
        ref = f.GetReference()
        f.SetOrientationDegrees(0)
        f.SetPosition(src.xy(0, 0))
        edges = [g.GetBoundingBox() for g in f.GraphicalItems() if g.GetLayer() == pcb.F_CrtYd]
        box = [min(b.GetLeft() for b in edges), min(b.GetTop() for b in edges),
               max(b.GetRight() for b in edges), max(b.GetBottom() for b in edges)]
        parts[ref] = dict(value=design[ref]['value'], courtyard=[pcb.ToMM(x) for x in box],
                          pads=[[p.GetNumber(), p.GetNetname(), *pcb.ToMM(p.GetPosition()),
                                 *pcb.ToMM(p.GetSize())] for p in f.Pads()])
    return dict(outline=list(map(list, src.CORNERS)), fixed={r: list(src.PLACEMENT[r][:3]) for r in FIXED}, parts=parts)


if __name__ == '__main__':
    save(EVIDENCE / 'task.json', generate())
