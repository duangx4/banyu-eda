"""X1 C.9: move four vias away from mask openings on a frozen C.8 copy."""
from hashlib import sha256
import os
import re
import sys
from uuid import uuid4
from zipfile import ZipFile

PREFIX = 'X1-C-9-mask-'
if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    if sys.argv[1:] == ['edit']:
        os.environ['BANYU_X1_RUN'] = PREFIX + uuid4().hex
    elif (len(sys.argv) == 3 and sys.argv[1] in ('audit', 'pack', 'reopen') and
          re.fullmatch(PREFIX + '[0-9a-f]{32}', sys.argv[2])):
        os.environ['BANYU_X1_RUN'] = sys.argv[2]
    else:
        raise SystemExit('Use edit or audit|pack|reopen X1-C-9-mask-<id>')

from x1 import NAME, OUT, PCB, PRJ, REV_C, load
from c22 import paste_shapes
from critical_eco import check_geometry, check_parts
from revision import deliver, edit_copy, frozen_files, project_structure
from trace_angles import native_junctions
from verify import active, require

SOURCE_HASH = '06636d31e698df3ad1abcb483ee9b4ed6958874de000b0be34983e9bfc128235'
ZIP_HASH = 'ccda7815f9272399d984b8c48e7eb7944fd4a069ced47b1fa90f7f3949b67aec'
PLAN = dict(baseline=SOURCE_HASH,
            remove=[('VCC_3V3', 1, 38.65, 23.65, 39.35, 23.65, .30)],
            add=[('VCC_3V3', 1, 38.663, 23.605, 38.708, 23.65, .30),
                 ('VCC_3V3', 1, 38.708, 23.65, 39.35, 23.65, .30)],
            oldVias=[('GND', 19.45, 1.8), ('GND', 12.35, 6.65), ('GND', 7.25, 11.2),
                     ('VCC_3V3', 38.65, 23.65)],
            newVias=[('GND', 17.93, 1.3), ('GND', 12.43, 6.65), ('GND', 6.9, 11.29),
                     ('VCC_3V3', 38.663, 23.605)])


def baseline():
    archives = [p for p in OUT.parent.glob('X1-C-8-ground-*/BanyuX1-RevC.8.zip')
                if sha256(p.read_bytes()).hexdigest() == ZIP_HASH]
    require(len(archives) == 1, 'expected frozen C.8 review package')
    base = archives[0].parent
    files = frozen_files(base, SOURCE_HASH)
    with ZipFile(archives[0]) as z:
        for name in ('BOM.csv', 'Gerber.zip', 'verification.json', 'ground-result.json', 'stackup.json'):
            require((base / name).read_bytes() == z.read('review/' + name), 'changed C.8 ' + name)
        for name, digest in files.items():
            item = next((base / NAME).rglob(name)).relative_to(base).as_posix()
            require(sha256(z.read(item)).hexdigest() == digest, 'C.8 archive mismatch ' + name)
    return base


def check_saved(base):
    require(project_structure(base / NAME) == project_structure(PRJ), 'project structure changed')
    check_parts(base, {})
    require(check_geometry(base, dict(PLAN, legend={}), set()) == (1, 2), 'unexpected U5 fanout')
    require(paste_shapes(base) == paste_shapes(OUT), 'paste changed')
    before, after = [native_junctions(active(p, 'PCB')) for p in (base / NAME / 'pcb/PCB1.epcb2', PCB)]
    require(before == after and len(after) == 21, 'acute junction delta')


def comparison():
    from mask_audit import compare
    require(__debug__ and REV_C, 'Rev C with assertions required')
    base = baseline()
    check_saved(base)
    return dict(revision='C.9', baseline='C.8', baselinePcbSha256=SOURCE_HASH, baselineZipSha256=ZIP_HASH,
                pcbSha256=sha256(PCB.read_bytes()).hexdigest(), **compare(base, PLAN),
                acutePairs=21, newAcute=0, pasteViaOverlaps=0, hardwareTested=False)


if __name__ == '__main__':
    if sys.argv[1:] == ['edit']:
        source = baseline()
        edit_copy(source, PREFIX, 'maskVias', PLAN)
        check_saved(source)
    else:
        deliver(sys.argv[1], 'C.9', 'maskVias', PLAN, comparison, 'mask-result.json')
