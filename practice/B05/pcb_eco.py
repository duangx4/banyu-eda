"""Local B05 worker. Run preview and apply in separate processes to isolate x1 paths."""
from hashlib import sha256
import json
import math
import re
from shutil import copytree, ignore_patterns
import sys

import c22
import power_bypass as bypass
import sdio
import critical_eco
from critical_paths import report, rounded
from paste_via import scan
from trace_angles import compare_junctions, native_junctions
from verify import active, require
from x1 import NAME, OUT, PCB, PRJ, REV_C, load, save


def preview(operation):
    checks = load(OUT / 'verification.json')
    require(checks['pins'] == 356 and checks['components'] == checks['models'] == 99 and
            checks['erc'] == checks['strictDrc'] == 0, 'baseline checks')
    hits = scan(OUT / 'Gerber.zip')['hits']
    if operation == 'c22':
        require(len(hits) == 1 and hits[0]['via_mm'] == [37.95, 24.6], 'C22 conflict not found')
        return dict(before=hits[0], net='VCC_3V3', moveViaMm=[37.95, 25.1], extendTopLineMm=.5,
                    minimumClearanceMm=.30)
    require(not hits, 'paste conflict in baseline')
    if operation in critical_eco.MODULES:
        return critical_eco.preview(operation)
    if operation == 'bypass':
        parts = load(OUT / 'final.json')['all']
        distances = {f'{ref}_to_U3_{pin}': round(math.dist(bypass.pad_xy(parts, ref, '1'),
                     bypass.pad_xy(parts, 'U3', pin)), 3) for ref, pin in [('C1', '6'), ('C2', '3')]}
        return dict(before=distances, positionsMmDeg={'C1': [18.8, 2, 90], 'C2': [19.55, 7.55, 270]},
                    gndViasMm=[[19.45, 1.8], [20.35, 8.25]], removedLines=4, addedLines=5,
                    nets=['USB_5V', 'EXT_5V', 'GND'], maximumPadMm=[2.5, 1.6], maximumGndMm=1.)
    before = rounded(sdio.metrics(report()))
    require(before['d3Loop'] and before['outliers'] == ['d0_ck', 'd2_ck'], 'SDIO baseline mismatch')
    return dict(before=before, remove=sdio.REMOVE, add=sdio.ADD, oldVias=sdio.OLD_VIAS,
                newVias=sdio.NEW_VIAS, targetDataVias=[2] * 4, exclusiveDeltaLimitMm=10)


def check_junctions(base):
    before = native_junctions(active(base / NAME / 'pcb/PCB1.epcb2', 'PCB'))
    after = native_junctions(active(PCB, 'PCB'))
    delta = compare_junctions(before, after)
    save(OUT / 'junctions.json', delta)
    require(not delta['blocked'], f"new acute centreline junctions: {delta['blocked']}")
    return dict(existingPairs=len(before), currentPairs=len(after), review=delta['review'])


def apply(job):
    operation = job['operation']
    base = OUT.parent / job['baseline']
    require(OUT.name == job['candidate'] and re.fullmatch(r'X1-C-(c22|2-power|3-sdio|[456]-(can|buck|crystal))-omp-[a-f0-9]{32}', OUT.name)
            and not OUT.exists() and base.resolve().parent == OUT.parent and base.name.startswith('X1-C'),
            'new isolated candidate required')
    if operation == 'c22':
        require(c22.prepare() == base, 'C22 baseline')
    elif operation == 'bypass':
        require(base.name.startswith('X1-C-c22-'), 'power baseline')
        bypass.prepare(base)
    else:
        OUT.mkdir()
        copytree(base / NAME, PRJ, ignore=ignore_patterns('*.log'))
    files = load(base / 'verification.json')['files']
    require({p.name: sha256(p.read_bytes()).hexdigest() for p in PRJ.rglob('*') if p.is_file()} == files
            and files['PCB1.epcb2'] == job['pcbSha256'], 'copied project differs from preview')
    if operation == 'c22':
        c22.edit()
        angles = check_junctions(base)
        c22.finish(base)
        result = load(OUT / 'c22-result.json')
        require(result['clearance_mm'] >= job['changes']['minimumClearanceMm'], 'clearance')
    elif operation == 'bypass':
        bypass.edit_and_reopen()
        angles = check_junctions(base)
        bypass.finish(base)
        result = load(OUT / 'power-bypass-result.json')
        c22.pack(load(OUT / 'verification.json'), 'C.2', 'power-bypass-result.json', 'PowerBypass.md')
    elif operation in critical_eco.MODULES:
        result = critical_eco.apply(base, job)
        angles = check_junctions(base)
        c22.pack(load(OUT / 'verification.json'), job['outputRevision'], 'critical-result.json', 'CriticalECO.md')
    else:
        sdio.edit()
        angles = check_junctions(base)
        require(not angles['review'], 'unexpected acute branch in fixed SDIO edit')
        sdio.finish(base, job['changes']['before'])
        result = load(OUT / 'sdio-result.json')
        c22.pack(load(OUT / 'verification.json'), 'C.3', 'sdio-result.json', 'SDIO.md')
    check = load(OUT / 'verification.json')
    require(check['files']['P1.esch2'] == files['P1.esch2'] and check['files']['PCB1.epcb2'] != files['PCB1.epcb2'],
            'schematic changed or PCB unchanged')
    save(OUT / 'eco.json', dict(operation=operation, before=job['changes']['before'], result=result, junctions=angles,
                               pcbSha256=sha256(PCB.read_bytes()).hexdigest(),
                               gerberSha256=sha256((OUT / 'Gerber.zip').read_bytes()).hexdigest()))


if __name__ == '__main__':
    stage, operation = sys.argv[1:]
    require(__debug__ and REV_C and operation in ('c22', 'bypass', 'sdio', *critical_eco.MODULES), 'unsupported B05 operation')
    if stage == 'preview':
        print(json.dumps(preview(operation)))
    elif stage == 'apply':
        job = json.load(sys.stdin)
        require(operation == job['operation'], 'operation mismatch')
        apply(job)
    else:
        raise ValueError('unknown stage')
