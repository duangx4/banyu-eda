"""Apply the two X1 C.7 junction corrections to a frozen C.6 copy."""
from hashlib import sha256
import json
import os
import re
from shutil import copytree, ignore_patterns
import subprocess
import sys
from uuid import uuid4

if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    if sys.argv[1:] == ['edit']:
        os.environ['BANYU_X1_RUN'] = 'X1-C-7-junctions-' + uuid4().hex
    elif (len(sys.argv) == 3 and sys.argv[1] in ('audit', 'pack', 'reopen') and
          re.fullmatch(r'X1-C-7-junctions-[0-9a-f]{32}', sys.argv[2])):
        os.environ['BANYU_X1_RUN'] = sys.argv[2]
    else:
        raise SystemExit('Use edit or audit|pack|reopen X1-C-7-junctions-<id>')

from x1 import HERE, NAME, OUT, PCB, PRJ, REV_C, action, cli, load, save
from c22 import pack, paste_shapes
from c7_audit import compare_gaps, outer_gaps, snapshot
from critical_eco import check_geometry, check_parts
from paste_via import scan
from release import checks
from revb import accept
from sdio import path
from trace_angles import compare_junctions, native_junctions
from verify import active, require

BASE = OUT.parent / 'X1-C-6-crystal-omp-29cee88361294ada894a22dbe6eee2ce'
SOURCE = BASE / NAME / 'pcb/PCB1.epcb2'
SOURCE_HASH = 'f5da0498423a9f9bdf00384e3ef745cb84ebecc93ea1147c4361bcbdc11fe8a2'
REMOVE = [
    *path('ADC_B', 16, (28.95, 29.35), (29.1, 29.2), (36.95, 29.2), (37, 29.25),
          (46.9, 29.25)),
    *path('SD_D3', 2, (33.7, 14.9), (32.95, 14.15), (31.6, 14.15)),
]
ADD = [
    # Preserve the existing escape via next to USER_N. Jog between the GND and 3V3 holes.
    *path('ADC_B', 2, (28.95, 29.35), (30.55, 29.35), (32.65, 31.45), (32.65, 32.15), (34.25, 33.75)),
    *path('ADC_B', 1, (34.25, 33.75), (35.6, 35.1), (40.55, 35.1)),
    *path('SD_D3', 2, (31.6, 14.15), (31.6, 14.9)),
]
OLD_VIAS = []
NEW_VIAS = [('ADC_B', 34.25, 33.75)]
CHANGES = dict(remove=REMOVE, add=ADD, oldVias=OLD_VIAS, newVias=NEW_VIAS)
PLAN = dict(baseline=SOURCE_HASH, **CHANGES)


def baseline():
    check = load(BASE / 'verification.json')
    require(check['files']['PCB1.epcb2'] == SOURCE_HASH and check['erc'] == check['strictDrc'] == 0,
            'expected verified C.6')
    for name, digest in check['files'].items():
        src, = (BASE / NAME).rglob(name)
        require(sha256(src.read_bytes()).hexdigest() == digest, 'changed baseline ' + name)
    return check['files']


def project_structure(project):
    data = load(project / (NAME + '.eprj3'))
    pcb, = data['profile']['pcbs'].values()
    require(pcb['version'] == str(pcb['updateTime']), 'inconsistent PCB timestamp')
    del pcb['version'], pcb['updateTime']
    return data


def check_run():
    require(load(OUT / 'plan.json') == json.loads(json.dumps(PLAN)), 'changed C.7 plan')
    ids = set()
    for stage in ('routeJunctions', 'check', 'final', 'board', 'model'):
        session, = load(OUT / (stage+'-session.json'))['sessions']
        require(session['closed'] is True and session['sessionId'], stage + ' session')
        ids.add(session['sessionId'])
    require(len(ids) == 5, 'session reuse')


def compare_copper():
    require(project_structure(BASE / NAME) == project_structure(PRJ), 'project structure changed')
    check_parts(BASE, {})
    counts = check_geometry(BASE, dict(CHANGES, legend={}), set())
    require(paste_shapes(BASE) == paste_shapes(OUT) and not scan(OUT / 'Gerber.zip')['hits'], 'paste changed or hit')
    before, after = [native_junctions(active(p, 'PCB')) for p in (SOURCE, PCB)]
    delta = compare_junctions(before, after)
    require(not delta['blocked'] and not delta['review'], 'new acute junctions')
    removed = [hit for hit in before if hit not in after]
    require([(h['net'], h['layer'], h['xy_mm']) for h in removed] == [
        ('ADC_B', 16, [46.9, 29.25]), ('SD_D3', 2, [33.7, 14.9])], 'unexpected junction delta')
    require(not any(h['net'] in ('SD_D3', 'ADC_B') for h in after), 'target acute junction remains')
    return delta, counts


def edit():
    require(__debug__ and REV_C and not OUT.exists() and OUT.name.startswith('X1-C-7-junctions-'), 'new copy required')
    doctor = cli.cli('doctor')
    require(doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == '4.1.128.eafc08c8',
            'check EDA client and CLI')
    files = baseline()
    print('Candidate', OUT.name, flush=True)
    OUT.mkdir()
    copytree(BASE / NAME, PRJ, ignore=ignore_patterns('*.log'))
    require({p.name: sha256(p.read_bytes()).hexdigest() for p in PRJ.rglob('*') if p.is_file()} == files,
            'copied project mismatch')
    save(OUT / 'plan.json', PLAN)
    result = action('routeJunctions', copyOnly=True, **CHANGES)
    require(result['errors'] == [] and result['pcb'] in load(PRJ / (NAME+'.eprj3'))['profile']['pcbs'],
            'wrong PCB or strict DRC failed')
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)
    check_run()
    summary = checks()
    accept()
    require(baseline() == files, 'baseline changed')
    require(summary['files'].keys() == files.keys() and summary['files']['PCB1.epcb2'] != SOURCE_HASH and
            all(files[n] == summary['files'][n] for n in ('P1.esch2', 'Schematic1.ecfg')), 'unexpected file change')
    delta, counts = compare_copper()
    save(OUT / 'junctions.json', delta)
    print('Verified line changes:', counts, 'acute pairs:', len(delta['before']), len(delta['after']))


def comparison():
    require(__debug__ and REV_C, 'C.7 audit requires assertions and Rev C')
    baseline()
    delta, counts = compare_copper()
    # X1 modules bind OUT on import. Re-read the frozen board in its own process.
    src = subprocess.check_output([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(HERE/'c7_audit.py')],
                                  env=dict(os.environ, BANYU_X1_RUN=BASE.name, BANYU_X1_REV='C'), timeout=60)
    before, after = json.loads(src), snapshot()
    old, new = before['adc'], after['adc']
    require((old['vias'], new['vias']) == (3, 4) and new['totalMm'] < old['totalMm'] and
            new['l3Mm'] < old['l3Mm'], 'ADC_B regression')
    require(after['d3'] == dict(before['d3'], branchMm=3.669) and before['d3']['branchMm'] == 5.33,
            'D3 branch or main path changed')
    expected = before['critical'].copy()
    expected['sdio'] = dict(expected['sdio'], totalVias=expected['sdio']['totalVias'] + 1)
    require(expected == after['critical'], 'critical paths changed')
    require(before['packages'] == after['packages'], 'package check changed')
    adjacent = compare_gaps(outer_gaps(BASE), outer_gaps(OUT))
    return dict(revision='C.7', baseline='C.6', baselinePcbSha256=SOURCE_HASH,
                pcbSha256=sha256(PCB.read_bytes()).hexdigest(), removedLines=counts[0], addedLines=counts[1],
                acuteBefore=len(delta['before']), acuteAfter=len(delta['after']), newAcute=0,
                before={name: before[name] for name in ('adc', 'd3')}, **after,
                adjacent=adjacent, pasteViaOverlaps=0, hardwareTested=False)


def deliver(stage):
    require(__debug__ and REV_C and OUT.is_dir(), 'existing C.7 run required')
    check_run()
    result = comparison()
    target = OUT / 'junction-result.json'
    archive = OUT / 'BanyuX1-RevC.7.zip'
    if stage == 'audit':
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    verification = load(OUT/'verification.json')
    require(verification['files']['PCB1.epcb2'] == result['pcbSha256'], 'candidate mismatch')
    if stage == 'pack':
        require(not archive.exists() and not target.exists(), 'already packaged')
        require(checks() == verification, 'changed candidate')
        accept()
        require(comparison() == result, 'inconsistent audit')
        save(target, result)
        pack(verification, 'C.7', target.name, 'RevC7.md')
        return
    require(stage == 'reopen' and load(target) == result, 'candidate report mismatch')
    job = dict(candidate=OUT.name, archive=archive.name, sha256=sha256(archive.read_bytes()).hexdigest(),
               expected=result['critical'], verification=verification, comparison=result)
    dest = 'X1-C-unpacked-' + uuid4().hex
    print('Reopen', dest, flush=True)
    subprocess.run([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(HERE/'reopen_eco.py')],
                   input=json.dumps(job).encode('ascii'), check=True, timeout=800,
                   env=dict(os.environ, BANYU_X1_RUN=dest, BANYU_X1_REV='C'))
    print(load(OUT.parent / dest / 'reopen.json'))


if __name__ == '__main__':
    if sys.argv[1:] == ['edit']:
        edit()
    else:
        deliver(sys.argv[1])
