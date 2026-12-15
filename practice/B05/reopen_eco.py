"""Re-export a verified review package in a new, isolated editor project."""
from hashlib import sha256
import json
import re
import sys
from zipfile import ZipFile

from critical_eco import MODULES
from critical_paths import report, rounded
from paste_via import scan
from release import checks
from revb import accept
from sdio import metrics as sdio_metrics
from simulation import bom
from verify import require
from x1 import NAME, OUT, REV_C, action, load, save

LOCAL_REVIEWS = {
    'BanyuX1-RevC.7.zip': ('X1-C-7-junctions-', 'junction-result.json'),
    'BanyuX1-RevC.8.zip': ('X1-C-8-ground-', 'ground-result.json'),
    'BanyuX1-RevC.9.zip': ('X1-C-9-mask-', 'mask-result.json'),
    'BanyuX1-RevC.10.zip': ('X1-C-10-bend-', 'bend-result.json'),
    'BanyuX1-RevC.11.zip': ('X1-C-11-power-', 'power-bends-result.json'),
}


def plot_commands(raw):
    # 4.1.128 can renumber D-codes and vary unused definitions on every export.
    apertures = {}
    for line in raw.splitlines():
        if definition := re.fullmatch(rb'%ADD(\d+)([A-Za-z][^*]*)\*%', line):
            require(definition[1] not in apertures, 'duplicate aperture')
            apertures[definition[1]] = definition[2]
        elif selection := re.fullmatch(rb'G54D(\d+)\*', line):
            require(selection[1] in apertures, 'undefined aperture')
            yield b'G54:' + apertures[selection[1]]
        else:
            require(not line.startswith((b'%ADD', b'G54')) and not re.search(rb'D[1-9]\d+\*', line),
                    'unsupported aperture syntax')
            yield line


def manufacturing_files(path):
    # Editor exports include a generation timestamp in Gerber and Excellon comments.
    date = rb'(?m)^((?:G04 |;)EasyEDA Pro(?: Client)? v[\d.]+, )\d{4}-\d\d-\d\d \d\d:\d\d:\d\d'
    with ZipFile(path) as z:
        names = [n for n in z.namelist() if n.startswith(('Gerber_', 'Drill_'))]
        require(len(names) == len(set(names)) and names, 'duplicate or missing manufacturing files')
        hashes = {}
        for name in names:
            data = re.sub(date, rb'\1', z.read(name))
            if name.startswith('Gerber_'):
                data = b'\n'.join(plot_commands(data))
            hashes[name] = sha256(data).hexdigest()
        return hashes


def unpack(job):
    require(__debug__ and REV_C and re.fullmatch('X1-C-unpacked-[0-9a-f]{32}', OUT.name), 'isolated copy required')
    require(isinstance(job['expected'], dict) and set(job['expected']) <= {'sdio', *MODULES}, 'invalid measurements')
    if job['archive'] in LOCAL_REVIEWS:
        prefix, report_name = LOCAL_REVIEWS[job['archive']]
        require(re.fullmatch(prefix + r'[a-f0-9]{32}', job['candidate']) and
                set(job['expected']) == {'sdio', *MODULES}, 'unexpected review package')
    else:
        require(re.fullmatch(r'X1-C-[\w-]+-omp-[a-f0-9]{32}', job['candidate']) and
                re.fullmatch(r'BanyuX1-RevC\.[1-6]\.zip', job['archive']), 'expected X1 review package')
    package = OUT.parent / job['candidate'] / job['archive']
    paths = ('BanyuX1-C.eprj3', 'pcb/PCB1.epcb2', 'sch/Schematic1/P1.esch2', 'sch/Schematic1/Schematic1.ecfg')
    with package.open('rb') as source:
        require(sha256(source.read()).hexdigest() == job['sha256'], 'package changed')
        with ZipFile(source) as z:
            require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), 'ambiguous archive')
            if job['archive'] in LOCAL_REVIEWS:
                require(json.loads(z.read('review/' + report_name)) == job['comparison'], 'package comparison')
            OUT.mkdir()
            for path in paths:
                item = NAME + '/' + path
                require(sha256(z.read(item)).hexdigest() == job['verification']['files'][path.split('/')[-1]], item)
                z.extract(item, OUT)
            for name in ('BOM.csv', 'Gerber.zip', 'verification.json'):
                z.extract('review/' + name, OUT)
    require(load(OUT / 'review/verification.json') == job['verification'], 'review metadata')


def verify(job):
    sessions = set()
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)
        session, = load(OUT / f'{stage}-session.json')['sessions']
        require(session['closed'] is True and session['sessionId'], stage + ' session')
        sessions.add(session['sessionId'])
    require(len(sessions) == 4, 'editor session reuse')
    require(checks() == job['verification'], 'reopened verification differs')
    accept()
    require(bom(OUT) == bom(OUT / 'review'), 'reopened BOM differs')
    files = manufacturing_files(OUT / 'review/Gerber.zip')
    fresh = manufacturing_files(OUT / 'Gerber.zip')
    for name in files.keys() | fresh.keys():
        require(files.get(name) == fresh.get(name), 're-export differs: ' + name)
    require(not scan(OUT / 'Gerber.zip')['hits'], 'paste/drill conflict')
    current = report()
    for op, expected in job['expected'].items():
        if op == 'sdio':
            # The CAN termination revision removes one via outside the SDIO bus.
            actual = sdio_metrics(current)
            expected = {**expected, 'totalVias': job['verification']['vias']}
        else:
            actual = MODULES[op].metrics(current)
        require(rounded(actual) == expected, 'changed after later revision or reopen: ' + op)
    if job['archive'] in LOCAL_REVIEWS:
        if job['archive'] == 'BanyuX1-RevC.11.zip':
            from rev_c11 import comparison
        elif job['archive'] == 'BanyuX1-RevC.10.zip':
            from rev_c10 import comparison
        elif job['archive'] == 'BanyuX1-RevC.9.zip':
            from rev_c9 import comparison
        elif job['archive'] == 'BanyuX1-RevC.8.zip':
            from rev_c8 import comparison
        else:
            from rev_c7 import comparison
        require(len(files) == 16 and comparison() == job['comparison'], 'package audit mismatch')
    save(OUT / 'reopen.json', dict(archiveSha256=job['sha256'], sessionsClosed=len(sessions),
         nativeFilesMatched=True, bomMatched=True, manufacturingFilesMatched=len(files),
         pasteViaOverlaps=0, metricsMatched=list(reversed(job['expected'])), hardwareTested=False))


if __name__ == '__main__':
    request = json.load(sys.stdin)
    unpack(request)
    verify(request)
