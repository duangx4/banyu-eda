"""Replay the C22 via correction in a new Rev C working copy."""
import os
import json
from collections import Counter
from datetime import datetime
from hashlib import sha256
from shutil import copytree, ignore_patterns
from zipfile import ZipFile, ZIP_DEFLATED

if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    os.environ['BANYU_X1_RUN'] = 'X1-C-c22-' + datetime.now().strftime('%Y%m%d-%H%M%S')

from x1 import OUT, PRJ, PCB, NAME, REV_C, HERE, action, load, save
from verify import active, require
from paste_via import holes, openings, scan
from release import checks
from revb import accept
from simulation import bom


def prepare():
    require(__debug__, 'run with assertions enabled')
    require(REV_C and OUT.name.startswith('X1-C-c22-') and not OUT.exists(), 'new copy required')
    baseline = OUT.parent / 'X1-C'
    source = baseline / NAME
    for name, digest in load(baseline / 'verification.json')['files'].items():
        require(sha256(next(source.rglob(name)).read_bytes()).hexdigest() == digest, name)
    before = scan(baseline / 'Gerber.zip')
    require(len(before['hits']) == 1 and before['hits'][0]['via_mm'] == [37.95, 24.6],
            'expected exactly one C22 overlap')
    OUT.mkdir()
    copytree(source, PRJ, ignore=ignore_patterns('*.log'))
    print('Copy:', OUT, flush=True)
    return baseline


def edit():
    require(OUT.name.startswith('X1-C-c22-') and REV_C, 'copy only')
    result = action('moveC22Via', copyOnly=True)
    require(result['errors'] == [], 'via edit failed strict DRC')
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)


def geometry(pcb):
    # Ignore regenerated fill tessellation and document bookkeeping.
    return Counter((k, json.dumps(v, sort_keys=True)) for k, v in active(pcb, 'PCB')
                   if k not in ('POURED', 'DOCHEAD'))


def drills(folder):
    with ZipFile(folder / 'Gerber.zip') as z:
        data = z.read('Drill_PTH_Through_Via.DRL').decode()
    return Counter((pt.x, pt.y, diameter) for pt, diameter in holes(data))


def paste_shapes(folder):
    # Unused aperture definitions can change on re-export.
    with ZipFile(folder / 'Gerber.zip') as z:
        data = z.read('Gerber_TopPasteMaskLayer.GTP').decode()
    return Counter((kind, shape.normalize().wkb) for kind, shape in openings(data))


def finish(base):
    report = checks()
    accept()
    require(load(base / 'final.json')['all'] == load(OUT / 'final.json')['all'], 'component diff')
    require(bom(base) == bom(OUT), 'BOM diff')
    old, new = geometry(base / NAME / 'pcb/PCB1.epcb2'), geometry(PCB)
    for diff, y in ((old - new, 24.6), (new - old, 25.1)):
        require(Counter(k for k, _ in diff.elements()) == {'VIA': 1, 'LINE': 1}, 'unexpected changes')
        require(all(json.loads(row)['netName'] == 'VCC_3V3' for _, row in diff), 'wrong net')
        data = {kind: json.loads(row) for kind, row in diff}
        line, via = data['LINE'], data['VIA']
        require(line['layerId'] == 1 and round(line['startX'] * .0254, 3) == 37.95 and
                round(-line['startY'] * .0254, 3) == y and round(line['endX'] * .0254, 3) == 37.95 and
                round(-line['endY'] * .0254, 3) == 24.18, 'C22 line endpoints')
        require(round(via['centerX'] * .0254, 3) == 37.95 and round(-via['centerY'] * .0254, 3) == y and
                round(via['viaDiameter'] * .0254, 3) == .52, 'C22 via position or diameter')
    prev, now = drills(base), drills(OUT)
    require(prev - now == {(37.95, 24.6, .30): 1} and now - prev == {(37.95, 25.1, .30): 1},
            'unexpected drill diff')
    before, after = [scan(p / 'Gerber.zip') for p in (base, OUT)]
    require(before['apertures'] == after['apertures'] and not after['hits'], 'paste conflict')
    require(paste_shapes(base) == paste_shapes(OUT), 'paste changed')
    lower_edge = before['hits'][0]['opening_mm'][3]
    summary = dict(case='B05-C.1', before=before, after=after,
                   clearance_mm=round(25.1 - .15 - lower_edge, 5),
                   changed=['VCC_3V3 via', 'VCC_3V3 L1 line'], unchangedBOM=True,
                   pins=report['pins'], strictDrc=report['strictDrc'], erc=report['erc'],
                   hardwareTested=False, gerberSHA256=sha256((OUT/'Gerber.zip').read_bytes()).hexdigest())
    save(OUT / 'c22-result.json', summary)
    pack(report, 'C.1', 'c22-result.json', 'C22.md')


def pack(report, revision, comparison, readme):
    archive = OUT / f'BanyuX1-Rev{revision}.zip'
    with ZipFile(archive, 'x', compression=ZIP_DEFLATED) as z:
        for name in report['files']:
            path = next(PRJ.rglob(name))
            z.write(path, path.relative_to(OUT))
        for name in ('BOM.csv', 'Gerber.zip', 'verification.json', comparison, 'stackup.json',
                     'mechanical.json', 'component-audit.json', 'electrical.json', 'return-map.png'):
            z.write(OUT / name, 'review/' + name)
        z.write(HERE / readme, 'README.md')
    with ZipFile(archive) as z:
        require(z.testzip() is None, 'archive CRC')
        for p in PRJ.rglob('*'):
            if p.name in report['files']:
                require(z.read(p.relative_to(OUT).as_posix()) == p.read_bytes(), p.name)
    print('Verified:', archive, flush=True)


if __name__ == '__main__':
    baseline = prepare()
    edit()
    finish(baseline)
