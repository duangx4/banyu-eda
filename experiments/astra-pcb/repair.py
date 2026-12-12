"""Evaluate one isolated post-route intervention on a fresh copy; no rerouting."""
import argparse
from pathlib import Path
import shutil

from run import builder, checker, pcb, bounds, LABEL_OFFSETS
from layout import FIXED, box, overlap, inside
from task import read, save


def main():
    p = argparse.ArgumentParser()
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('mode', choices=['width', 'silk', 'silk-auto'])
    args = p.parse_args()
    src = args.source.resolve()
    out = args.output.resolve()
    data = read(src/'result.json')
    drc = read(src/'v1/drc.json')
    expected = 'track_width' if args.mode == 'width' else 'silk_over_copper'
    if (data['passed'] or drc['unconnected_items'] or drc['schematic_parity'] or
            {v['type'] for v in drc['violations']} != {expected}):
        raise ValueError('Not an isolated defect of the requested type')
    out.mkdir(parents=True, exist_ok=False)
    target = out/'v1'
    target.mkdir()
    board = pcb.LoadBoard(str(src/'v1/Breath555.kicad_pcb'))
    pro = shutil.copy(src/'v1/Breath555.kicad_pro',target)
    changes = []
    if args.mode == 'width':
        settings = read(Path(pro))
        min_width = settings['board']['design_settings']['rules']['min_track_width']
        default, = settings['net_settings']['classes']
        for track in board.GetTracks():
            if not isinstance(track,pcb.PCB_VIA) and track.GetWidth() < pcb.FromMM(min_width):
                changes.append([track.GetNetname(), pcb.ToMM(track.GetStart()), pcb.ToMM(track.GetEnd()),
                                pcb.ToMM(track.GetWidth()), default['track_width']])
                track.SetWidth(pcb.FromMM(default['track_width']))
    else:
        # The control's J1 label was clipped by R1. Move that field only.
        field = board.FindFootprintByReference('J1').Reference()
        old = pcb.ToMM(field.GetPosition())
        if args.mode == 'silk':
            field.SetPosition(builder.xy(103,99.6))
        else:
            reserved = [box(r,pos) for r,pos in (FIXED | data['placement']).items()]
            reserved += [bounds(f.Reference()) for f in board.GetFootprints() if f.GetReference() != 'J1']
            reserved += [bounds(d) for d in board.GetDrawings() if d.GetLayer() == pcb.F_SilkS]
            for dx,dy in LABEL_OFFSETS:
                field.SetPosition(builder.xy(old[0]+dx, old[1]+dy))
                rect = bounds(field)
                if inside(rect) and not any(overlap(rect,b,.28) for b in reserved):
                    break
            else:
                raise RuntimeError('Cannot relocate J1 label')
        changes.append(['J1', old, pcb.ToMM(field.GetPosition())])
    if not changes or not pcb.SaveBoard(str(target/'Breath555.kicad_pcb'),board):
        raise RuntimeError('No repair saved')
    report = dict(passed=False, mode=args.mode, changes=changes, placement=data['placement'],
                  pin_mm=data['pin_mm'], hpwl_mm=data['hpwl_mm'])
    try:
        report['board'] = checker.check_revision(out, 'v1')
        report['passed'] = True
    finally:
        save(out/'result.json',report)
        print(report['passed'], changes)


if __name__ == '__main__':
    main()
