"""Shorten two X1 top-layer power branches in a frozen C.10 copy."""
from hashlib import sha256
import json
import os
import re
import sys
from uuid import uuid4

PREFIX = 'X1-C-11-power-'
if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    if sys.argv[1:] == ['edit']:
        os.environ['BANYU_X1_RUN'] = PREFIX + uuid4().hex
    elif (len(sys.argv) == 3 and sys.argv[1] in ('audit', 'pack', 'reopen', 'cycle') and
          re.fullmatch(PREFIX + '[0-9a-f]{32}', sys.argv[2])):
        os.environ['BANYU_X1_RUN'] = sys.argv[2]
    else:
        raise SystemExit('Use edit or audit|pack|reopen X1-C-11-power-<id>')

from x1 import NAME, OUT, PCB, REV_C, load, save
from buck_loop import path
from rev_c10 import PARTS_HASH, check_trace_edit
from revision import deliver, edit_copy, frozen_review
from trace_angles import native_junctions, right_angle_bends
from verify import require

SOURCE_HASH = 'c46e2b174912b6129be36f95ced0a8e213576b8db942287f4d77cc3838927b48'
ZIP_HASH = 'f4204d118b27085e4bb166a38c6406e0a96e57d515cae8ba7b86945d2f2ed73d'
USB, VOS = 'USB_5V', 'VCC_3V3'
C1 = (18.80108, 2.70002)
TEE = (19.05, 4.2)
PLAN = dict(baseline=SOURCE_HASH, oldVias=[], newVias=[], remove=[
    *path(USB, .16, (18.25, 4.4), (18.25, 4.1), (19, 4.1)),
    *path(USB, .30, (19, 4.1), (19, 2.70002), C1),
    *path(USB, .30, (18.45, 4.2), (20, 4.2)),
    *path(VOS, .17, (11.8, 5.25), (9.35, 5.25), (9.35, 6.65)),
], add=[
    *path(USB, .30, C1, (19.05, 2.94894), TEE),
    *path(USB, .30, (18.45, 4.2), TEE, (20, 4.2)),
    *path(VOS, .17, (11.8, 5.25), (10.75, 5.25), (9.35, 6.65)),
])


def baseline():
    return frozen_review('X1-C-10-bend-*/BanyuX1-RevC.10.zip', 'bend-result.json', SOURCE_HASH, ZIP_HASH,
                         parts_hash=PARTS_HASH)


def check_angles(old, new):
    a, b = [native_junctions(items, screen=right_angle_bends) for items in (old, new)]
    targets = {(USB, 18.25, 4.1), (USB, 19, 4.1), (USB, 19, 2.70002), (VOS, 9.35, 5.25)}
    removed = [h for h in a if h['layer'] == 1 and not h['at_via'] and (h['net'], *h['xy_mm']) in targets]
    require(len(removed) == len(targets) and b == [h for h in a if h not in removed], 'right-angle delta')
    before, after = map(native_junctions, (old, new))
    branch, = [h for h in before if h['net'] == USB and h['layer'] == 1 and h['xy_mm'] == [18.25, 4.4]]
    require(branch['arms'] == 3 and after == [h for h in before if h != branch], 'acute junction delta')
    return dict(removedCorners=removed, remainingRightAngles=b, removedAcute=branch, acutePairs=len(after))


def comparison():
    from power_bend_audit import compare
    require(__debug__ and REV_C, 'Rev C with assertions required')
    base = baseline()
    angles = check_angles(*check_trace_edit(base, PLAN))
    return dict(revision='C.11', baseline='C.10', baselinePcbSha256=SOURCE_HASH, baselineZipSha256=ZIP_HASH,
                pcbSha256=sha256(PCB.read_bytes()).hexdigest(), **angles, **compare(base),
                newAcute=0, pasteViaOverlaps=0, hardwareTested=False)


def cycle(approved):
    from board_tools import scan
    require(approved == json.loads(json.dumps(PLAN)), 'changed recipe')
    source = baseline()
    edit_copy(source, PREFIX, 'powerBends', PLAN)
    check_angles(*check_trace_edit(source, PLAN))
    args = ('C.11', 'powerBends', PLAN, comparison, 'power-bends-result.json')
    deliver('pack', *args)
    reopened = deliver('reopen', *args)
    after = scan(reopened, NAME, ['angles', 'reference', 'mask'], 'all')
    require(not after['angles']['right'] and after['pcbSha256'] == sha256(PCB.read_bytes()).hexdigest(),
            'reopened PCB or bends differ')
    save(OUT / 'cycle.json', dict(reopened=reopened.name, after=after, checks=load(reopened/'verification.json'),
                                  audit=load(reopened/'reopen.json')))


if __name__ == '__main__':
    if sys.argv[1] == 'cycle':
        cycle(json.load(sys.stdin))
    elif sys.argv[1:] == ['edit']:
        source = baseline()
        edit_copy(source, PREFIX, 'powerBends', PLAN)
        check_angles(*check_trace_edit(source, PLAN))
    else:
        deliver(sys.argv[1], 'C.11', 'powerBends', PLAN, comparison, 'power-bends-result.json')
