"""Replace the X1 IMU clock's top-layer right angle in a frozen C.9 copy."""
from hashlib import sha256
import os
import re
import sys
from uuid import uuid4

PREFIX = 'X1-C-10-bend-'
if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    if sys.argv[1:] == ['edit']:
        os.environ['BANYU_X1_RUN'] = PREFIX + uuid4().hex
    elif (len(sys.argv) == 3 and sys.argv[1] in ('audit', 'pack', 'reopen') and
          re.fullmatch(PREFIX + '[0-9a-f]{32}', sys.argv[2])):
        os.environ['BANYU_X1_RUN'] = sys.argv[2]
    else:
        raise SystemExit('Use edit or audit|pack|reopen X1-C-10-bend-<id>')

from x1 import NAME, OUT, PCB, PRJ, REV_C
from c22 import paste_shapes
from critical_eco import check_geometry, check_parts
from revision import deliver, edit_copy, frozen_review, project_structure
from sdio import path
from trace_angles import native_junctions, right_angle_bends
from verify import active, require

SOURCE_HASH = 'd5d3bcfd46a1558a4b8245b27608122786ec7089d19e1fedfa599dbc687bfe81'
ZIP_HASH = '1187653ad3e64d31b372aed329f6ab734f6175ba50a76690fdc40f7f197b55ef'
PARTS_HASH = '6349b63d08081a32f093fac91baaec18c3e84ead6908cfdc815e3c4996d5ec72'
PLAN = dict(baseline=SOURCE_HASH, oldVias=[], newVias=[],
            remove=path('IMU_SCK', 1, (40.6, 26), (40.75, 26.15), (40.75, 26.25), (40.1, 26.9), (39.55, 26.35)),
            add=path('IMU_SCK', 1, (40.6, 26), (40.25, 26.35), (39.55, 26.35)))


def baseline():
    return frozen_review('X1-C-9-mask-*/BanyuX1-RevC.9.zip', 'mask-result.json', SOURCE_HASH, ZIP_HASH,
                         parts_hash=PARTS_HASH)


def check_trace_edit(base, plan):
    require(project_structure(base / NAME) == project_structure(PRJ), 'project structure changed')
    for name in ('P1.esch2', 'Schematic1.ecfg'):
        path = 'sch/Schematic1/' + name
        require((base / NAME / path).read_bytes() == (PRJ / path).read_bytes(), 'changed schematic ' + name)
    check_parts(base, {})
    expected = len(plan['remove']), len(plan['add'])
    require(check_geometry(base, dict(plan, legend={}), set()) == expected, 'unexpected trace edits')
    require(paste_shapes(base) == paste_shapes(OUT), 'paste changed')
    return [active(p, 'PCB') for p in (base / NAME / 'pcb/PCB1.epcb2', PCB)]


def check_saved(base):
    old, new = check_trace_edit(base, PLAN)
    acute = native_junctions(old)
    require(acute == native_junctions(new) and not any(h['net'] == 'IMU_SCK' for h in acute), 'acute bend')
    a, b = [native_junctions(items, screen=right_angle_bends) for items in (old, new)]
    clock, = [h for h in a if h['net'] == 'IMU_SCK']
    require(clock['layer'] == 1 and clock['xy_mm'] == [40.1, 26.9] and not clock['at_via'] and
            b == [h for h in a if h != clock], 'unexpected right-angle change')
    return dict(acutePairs=len(acute), removedCorner=clock, remainingRightAngles=b)


def comparison():
    from bend_audit import compare
    require(__debug__ and REV_C, 'Rev C with assertions required')
    base = baseline()
    return dict(revision='C.10', baseline='C.9', baselinePcbSha256=SOURCE_HASH, baselineZipSha256=ZIP_HASH,
                pcbSha256=sha256(PCB.read_bytes()).hexdigest(), **check_saved(base), **compare(base),
                newAcute=0, pasteViaOverlaps=0, hardwareTested=False)


if __name__ == '__main__':
    if sys.argv[1:] == ['edit']:
        source = baseline()
        edit_copy(source, PREFIX, 'clockBend', PLAN)
        check_saved(source)
    else:
        deliver(sys.argv[1], 'C.10', 'clockBend', PLAN, comparison, 'bend-result.json')
