"""Copy, save and re-export a frozen X1 Rev C project with one editor operation."""
from hashlib import sha256
from io import BytesIO
import json
import os
from shutil import copytree, ignore_patterns
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile

from c22 import pack
from release import checks
from revb import accept
from verify import require
from x1 import HERE, NAME, OUT, PRJ, REV_C, action, cli, load, save


def frozen_files(base, source_hash):
    check = load(base / 'verification.json')
    require(check['files']['PCB1.epcb2'] == source_hash and check['erc'] == check['strictDrc'] == 0,
            'expected verified baseline')
    for name, digest in check['files'].items():
        src, = (base / NAME).rglob(name)
        require(sha256(src.read_bytes()).hexdigest() == digest, 'changed baseline ' + name)
    return check['files']


def checked_parts(base, digest):
    parts = load(base / 'board.json')
    require(parts == load(base / 'final.json')['all'] and
            sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest() == digest, 'baseline part readback')


def frozen_review(pattern, report_name, source_hash, zip_hash, *, parts_hash=None):
    archives = [(p.parent, data) for p in OUT.parent.glob(pattern)
                if sha256(data := p.read_bytes()).hexdigest() == zip_hash]
    require(len(archives) == 1, 'expected one frozen review package: ' + pattern)
    source, data = archives[0]
    base = source
    review = ('BOM.csv', 'Gerber.zip', 'verification.json', report_name, 'stackup.json')
    with ZipFile(BytesIO(data)) as z:
        require(len(set(z.namelist())) == len(z.namelist()), 'ambiguous review package')
        if parts_hash:
            # The editor can persist layer visibility and new object IDs in the working project.
            base = OUT.parent / ('X1-C-frozen-' + zip_hash[:16])
            if not base.exists():
                checked_parts(source, parts_hash)
                base.mkdir()
                for path in (NAME + '.eprj3', 'pcb/PCB1.epcb2', 'sch/Schematic1/P1.esch2',
                             'sch/Schematic1/Schematic1.ecfg'):
                    z.extract(NAME + '/' + path, base)
                for name in review:
                    (base / name).write_bytes(z.read('review/' + name))
                for name in ('board.json', 'final.json'):
                    (base / name).write_bytes((source / name).read_bytes())
            checked_parts(base, parts_hash)
        files = frozen_files(base, source_hash)
        for name in review:
            require((base / name).read_bytes() == z.read('review/' + name), 'changed baseline ' + name)
        for name, digest in files.items():
            item = next((base / NAME).rglob(name)).relative_to(base).as_posix()
            require(sha256(z.read(item)).hexdigest() == digest, 'archive mismatch ' + name)
    return base


def project_structure(project):
    data = load(project / (NAME + '.eprj3'))
    pcb, = data['profile']['pcbs'].values()
    require(pcb['version'] == str(pcb['updateTime']), 'inconsistent PCB timestamp')
    del pcb['version'], pcb['updateTime']
    return data


def check_run(operation, plan):
    require(load(OUT / 'plan.json') == json.loads(json.dumps(plan)), 'changed revision plan')
    ids = set()
    for stage in (operation, 'check', 'final', 'board', 'model'):
        session, = load(OUT / (stage+'-session.json'))['sessions']
        require(session['closed'] is True and session['sessionId'], stage + ' session')
        ids.add(session['sessionId'])
    require(len(ids) == 5, 'session reuse')


def edit_copy(base, prefix, operation, plan):
    require(__debug__ and REV_C and not OUT.exists() and OUT.name.startswith(prefix), 'new copy required')
    doctor = cli.cli('doctor')
    require(doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == '4.1.128.eafc08c8',
            'check EDA client and CLI')
    files = frozen_files(base, plan['baseline'])
    print('Candidate', OUT.name, flush=True)
    OUT.mkdir()
    copytree(base / NAME, PRJ, ignore=ignore_patterns('*.log'))
    require({p.name: sha256(p.read_bytes()).hexdigest() for p in PRJ.rglob('*') if p.is_file()} == files,
            'copied project mismatch')
    save(OUT / 'plan.json', plan)
    changes = {k: plan[k] for k in ('remove', 'add', 'oldVias', 'newVias')}
    result = action(operation, copyOnly=True, **changes)
    require(result['errors'] == [] and result['pcb'] in load(PRJ / (NAME+'.eprj3'))['profile']['pcbs'],
            'wrong PCB or strict DRC failed')
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)
    check_run(operation, plan)
    summary = checks()
    accept()
    require(frozen_files(base, plan['baseline']) == files, 'baseline changed')
    require(summary['files'].keys() == files.keys() and summary['files']['PCB1.epcb2'] != plan['baseline'] and
            all(files[n] == summary['files'][n] for n in ('P1.esch2', 'Schematic1.ecfg')), 'unexpected file change')


def deliver(stage, revision, operation, plan, comparison, report):
    require(__debug__ and REV_C and OUT.is_dir(), 'existing Rev C run required')
    check_run(operation, plan)
    result = comparison()
    require(result['revision'] == revision, 'wrong revision')
    target = OUT / report
    archive = OUT / f'BanyuX1-Rev{revision}.zip'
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
        pack(verification, revision, target.name, 'Rev' + revision.replace('.', '') + '.md')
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
    return OUT.parent / dest
