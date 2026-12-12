"""Summarize fresh V1 runs, including failed candidates, and compare the saved copper."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import pcbnew as pcb

from task import PRACTICE, read, save
sys.path.insert(0, str(PRACTICE / 'tools'))
import verify_native


def nanometres(*nums):
    return tuple(round(n * 1_000_000) for n in nums)


def source_geometry(board):
    shapes = Counter()
    lengths = Counter()
    for t in board.GetTracks():
        net = t.GetNetname()
        if isinstance(t,pcb.PCB_VIA):
            key = ('via',net,nanometres(*pcb.ToMM(t.GetPosition()),pcb.ToMM(t.GetWidth(pcb.F_Cu)),pcb.ToMM(t.GetDrillValue())))
        else:
            layer = {pcb.F_Cu:1, pcb.B_Cu:2}[t.GetLayer()]
            ends = sorted(nanometres(*pcb.ToMM(p)) for p in (t.GetStart(),t.GetEnd()))
            key = ('line', net, layer, t.GetWidth(), *ends)
            lengths[net] += t.GetLength()/1e6
        shapes[key] += 1
    return shapes, lengths


def saved_geometry(project):
    file, = project.rglob('*.epcb2')
    _, records = verify_native.pcb_contents(file)
    shapes = Counter()
    for (kind,record),n in records.items():
        d = json.loads(record)
        if kind == 'VIA':
            key = ('via',d['netName'],nanometres(.0254*d['centerX'],-.0254*d['centerY'],
                                         .0254*d['viaDiameter'],.0254*d['holeDiameter']))
        elif kind == 'LINE':
            ends = sorted(nanometres(.0254*x,-.0254*y) for x,y in d['endpoints'])
            key = ('line',d['netName'],d['layerId'],round(25400*d['width']),*ends)
        elif kind == 'BOARD_OUTLINE':
            continue
        else:
            raise ValueError(f'Unrecognized geometry: {kind}')
        shapes[key] += n
    return shapes


def audit(folder):
    rows = {}
    copper = {}
    for candidate in sorted(folder.glob('*/result.json')):
        path = candidate.parent
        if not (path/'v1/drc.json').is_file():
            continue
        result = read(candidate)
        drc = read(path/'v1/drc.json')
        board = path/'v1/Breath555.kicad_pcb'
        shapes, lengths = source_geometry(pcb.LoadBoard(str(board)))
        copper[path.name] = shapes
        rows[path.name] = dict(passed=result['passed'], sha256=hashlib.sha256(board.read_bytes()).hexdigest(),
            pins_mm=result['pin_mm'], hpwl_mm=result['hpwl_mm'], violations=Counter(v['type'] for v in drc['violations']),
            unconnected=len(drc['unconnected_items']), parity=len(drc['schematic_parity']),
            net_mm={k:round(v,4) for k,v in sorted(lengths.items())}, length_mm=round(sum(lengths.values()),3),
            vias=sum(n for shape,n in shapes.items() if shape[0]=='via'))
    native = read(folder/'native63/verification.json')
    target = copper['a63-local']
    saved = saved_geometry(folder/'native63/v1')
    checks = dict(nativePassed=native['passed'], sameSource=rows['a63-local']['sha256']==native['sha256']['Breath555.kicad_pcb'],
                  repeatedCopper=target==copper['a63-repeat'], silkRepairPreservesCopper=copper['base-local']==copper['base-auto'],
                  savedCopper=target==saved)
    if target != saved:
        print('Missing:',(target-saved).most_common(2),'Extra:',(saved-target).most_common(2))
    print(checks)
    return dict(checks=checks, runs=rows, native=native['versions']['v1'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    summary = audit(args.folder)
    save(args.output,summary)
    sys.exit(0 if all(summary['checks'].values()) else 1)
