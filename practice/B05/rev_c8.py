"""X1 C.8: Y2 and IMU ground vias, plus the affected bottom IMU clock segment."""
from hashlib import sha256
import os
import re
import sys
from uuid import uuid4
from zipfile import ZipFile

PREFIX = 'X1-C-8-ground-'
if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    if sys.argv[1:] == ['edit']:
        os.environ['BANYU_X1_RUN'] = PREFIX + uuid4().hex
    elif (len(sys.argv) == 3 and sys.argv[1] in ('audit', 'pack', 'reopen') and
          re.fullmatch(PREFIX + '[0-9a-f]{32}', sys.argv[2])):
        os.environ['BANYU_X1_RUN'] = sys.argv[2]
    else:
        raise SystemExit('Use edit or audit|pack|reopen X1-C-8-ground-<id>')

from x1 import NAME, OUT, PCB, PRJ, REV_C, load
from c22 import paste_shapes
from c7_audit import compare_gaps, outer_gaps, snapshot
from critical_eco import check_geometry, check_parts
from ground_audit import compare_areas, measure, validate
from paste_via import scan
from revision import deliver, edit_copy, frozen_files, project_structure
from sdio import path
from trace_angles import native_junctions
from verify import active, require

SOURCE_HASH = 'a0e6fbd06c769632896a9302110ba0491e5bde03a1ef66822e51d1371b916f05'
ZIP_HASH = 'be59d00928b121f9ef9efe983f51168c5b35dbdc3c95861b169c25d101438e9c'
PLAN = dict(baseline=SOURCE_HASH,
            remove=path('IMU_SCK', 2, (39.55, 26.35), (37.8, 26.35), (35.7, 24.25)),
            add=path('IMU_SCK', 2, (39.55, 26.35), (39.35, 26.15), (37.4, 26.15),
                     (36.55, 25.3), (36.55, 24.8), (36, 24.25), (35.7, 24.25)),
            oldVias=[('GND', 23.3, 32.05), ('GND', 25.2, 35.6)],
            newVias=[('GND', 23.3, 33.85), ('GND', 37.25, 24.95), ('GND', 25.3, 35.8)])


def baseline():
    archives = [p for p in OUT.parent.glob('X1-C-7-junctions-*/BanyuX1-RevC.7.zip')
                if sha256(p.read_bytes()).hexdigest() == ZIP_HASH]
    require(len(archives) == 1, 'expected one frozen C.7 review package')
    base = archives[0].parent
    frozen_files(base, SOURCE_HASH)
    with ZipFile(archives[0]) as z:
        for name in ('BOM.csv', 'Gerber.zip', 'verification.json', 'junction-result.json'):
            require((base / name).read_bytes() == z.read('review/' + name), 'changed C.7 ' + name)
    return base


def check_saved(base):
    require(project_structure(base / NAME) == project_structure(PRJ), 'project structure changed')
    check_parts(base, {})
    require(check_geometry(base, dict(PLAN, legend={}), set()) == (2, 6), 'unexpected clock edits')
    require(paste_shapes(base) == paste_shapes(OUT), 'paste changed')
    paste = scan(OUT / 'Gerber.zip')
    require(not paste['hits'] and paste['vias'] == 208 and sum(paste['apertures'].values()) == 326,
            'paste or via drill mismatch')
    before, after = [native_junctions(active(p, 'PCB')) for p in (base / NAME / 'pcb/PCB1.epcb2', PCB)]
    require(before == after and len(after) == 21, 'acute junction delta')


def compare_metrics(old, new):
    expected = old['critical'].copy()
    expected['sdio'] = dict(expected['sdio'], totalVias=208)
    require(expected == new['critical'], 'critical path regression')
    for field in ('usbVoidsMm2', 'adc', 'd3'):
        require(old[field] == new[field], field + ' changed')
    a, b = old['packages'], new['packages']
    pairs = dict(a['pairs'], C22=b['pairs']['C22'])
    require(b == dict(a, pairs=pairs, straightReturnReview=[],
                      viaRingsInsideProjection={'U5': [], 'Y1': [], 'Y2': []}), 'package regression')
    row = pairs['C22']
    require(row == dict(a['pairs']['C22'], straight=True, via=row['via']), 'C22 feed or plane changed')


def comparison():
    require(__debug__ and REV_C, 'Rev C with assertions required')
    base = baseline()
    check_saved(base)
    current = snapshot()
    compare_metrics(load(base / 'junction-result.json'), current)
    adjacent = compare_gaps(outer_gaps(base), outer_gaps(OUT), excluded=(), shifts={})
    require(adjacent['comparedNetLayers'] == 107, 'incomplete outer layer comparison')
    before, old_widths = measure(base)
    after, new_widths = measure(OUT)
    full_width = compare_areas(old_widths, new_widths)
    require(full_width['comparedNetLayers'] == 107, 'incomplete trace width comparison')
    validate(before, after, PLAN)
    return dict(revision='C.8', baseline='C.7', baselinePcbSha256=SOURCE_HASH, baselineZipSha256=ZIP_HASH,
                pcbSha256=sha256(PCB.read_bytes()).hexdigest(), **current, adjacent=adjacent,
                fullWidth=full_width, before=before, after=after, acutePairs=21, newAcute=0,
                pasteViaOverlaps=0, hardwareTested=False)


if __name__ == '__main__':
    if sys.argv[1:] == ['edit']:
        source = baseline()
        edit_copy(source, PREFIX, 'groundVias', PLAN)
        check_saved(source)
    else:
        deliver(sys.argv[1], 'C.8', 'groundVias', PLAN, comparison, 'ground-result.json')
