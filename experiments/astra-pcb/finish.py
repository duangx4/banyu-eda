"""Finish a fresh copy of the specific 555 Astra candidate using native copper pours."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import shutil
import time

from shapely.geometry import Polygon
from native import build, verify, verify_v1, EVENT
from task import read, save

BASE = EVENT/'native-replay/astra-pcb-1212/native63'
SOURCE = BASE/'v1/Breathe'
PINS = {'V_{SS}':'VSS', 'V_{DD}':'VDD', 'V_{BAT}':'VBAT'}
SILK = {
    'J1':(103,99.5), 'J2':(106,81.1), 'SW1':(120.7,100.3),
    'R1':(106,96.1), 'R2':(108,96.1), 'R3':(116.1,96.7),
    'U1':(108.5,94.6), 'C1':(113.85,98.7), 'C2':(111.5,89.4),
    'U2':(122,87.95), 'C4':(118.65,86.5), 'C5':(120.2,97.4),
    'R4':(126.55,94.3), 'C3':(129,96), 'R5':(128.05,87.65),
    'R6':(132.55,85.3), 'C6':(135.95,89.15), 'U3':(134.25,90.6),
    'D1':(137.6,95.2), 'R7':(131.3,97.35), 'C7':(134.425,97.35),
}


def records(lines):
    doc = None
    for i,line in enumerate(lines):
        if not line.strip():
            continue
        head,raw = line.rstrip(b'\r\n').removesuffix(b'|').split(b'||',1)
        meta = json.loads(head)
        if not raw:
            continue
        d = json.loads(raw)
        if meta['type']=='DOCHEAD':
            doc = d['docType']
        yield i,doc,meta,d


def format_project(file, angles):
    lines = file.read_bytes().splitlines(keepends=True)
    changes = Counter()
    for i,doc,meta,d in records(lines):
        kind = meta['type']
        if doc=='SYMBOL' and kind=='ATTR' and d['key']=='Pin Name' and d['value'] in PINS:
            d['value'] = PINS[d['value']]
            if d['value'] in ('VDD','VSS'):
                d.update(rotation=0,align='CENTER_MIDDLE',y=15 if d['value']=='VDD' else -15)
            changes['pins'] += 1
        elif doc in ('PCB','FOOTPRINT') and kind=='ATTR' and d['key']=='Name' and d['layerId']==9:
            d.update(keyVisible=False,valueVisible=False)
            changes['names'] += 1
        elif doc=='FOOTPRINT' and kind=='STRING' and d['layerId']==9 and d['text'] in SILK:
            ref = d['text']
            size = .45 if ref[0] in 'RCD' else .75
            d.update(angle=(-angles[ref])%360,fontSize=size/.0254,strokeWidth=size*.16/.0254)
            if ref=='J2':
                d['y'] = -1.1/.0254
            changes['assembly'] += 1
        elif doc=='PCB' and kind=='ATTR' and d['key']=='Designator':
            x,y = SILK[d['value']]
            d.update(x=x/.0254,y=-y/.0254,angle=0,origin='CENTER_MIDDLE',
                     fontSize=.75/.0254,strokeWidth=.13/.0254,layerId=3,valueVisible=True)
            changes['silk'] += 1
        else:
            continue
        raw = lines[i]
        lines[i] = (raw.split(b'||',1)[0]+b'||'+json.dumps(d,ensure_ascii=False,separators=(',',':')).encode()
                    +b'|'+raw[len(raw.rstrip(b'\r\n')):])
    if changes['pins']!=3 or changes['assembly']!=21 or (file.suffix=='.epcb2' and changes['silk']!=21):
        raise ValueError(f'Unsupported source: {file} {changes}')
    file.write_bytes(b''.join(lines))
    return changes


def frozen(geometry):
    return Counter({(k,s):n for (k,s),n in geometry.items()
                    if k not in ('POUR','REGION') and json.loads(s).get('netName')!='GND'})


def outline(geometry):
    path, = [json.loads(s)['path'] for kind,s in geometry if kind=='BOARD_OUTLINE']
    if path[2]!='L' or len(path)!=19:
        raise ValueError('Unexpected board outline')
    nums = path[:2]+path[3:]
    # Keep a conservative 0.40 mm edge clearance plus 5 mil margin.
    region = Polygon(list(zip(nums[::2],nums[1::2]))).buffer(-(.40/.0254+5),join_style=2)
    flat = [round(v,6) for xy in region.exterior.coords for v in xy]
    return flat[:2]+['L']+flat[2:]


def digest():
    return {p.name:sha256(p.read_bytes()).hexdigest() for p in SOURCE.rglob('*')
            if p.suffix in ('.esch2','.epcb2','.eprj3')}


def run(out,vias,report):
    doctor = report['doctor'] = build.cli('doctor')
    if not doctor['connected'] or not doctor['versionMatch']:
        raise RuntimeError('CLI mismatch')
    baseline = read(BASE/'verification.json')
    dest = out/'Breathe'
    shutil.copytree(SOURCE,dest,ignore=shutil.ignore_patterns('debug.log'))
    project = dest/'Breathe.eprj3'
    pcb, = dest.rglob('*.epcb2')
    sch, = dest.rglob('*.esch2')
    parts,geometry = verify.pcb_contents(pcb)
    if verify.geometry_digest(geometry)!=baseline['versions']['v1']['geometry']['sha256']:
        raise ValueError('Unexpected input copper')
    pcb_id, = read(project)['profile']['pcbs']
    ids = [h['id'] for _,doc,h,d in records(pcb.read_bytes().splitlines())
           if doc=='PCB' and h['type']=='LINE' and d.get('netName')=='GND']
    settings = dict(pcbId=pcb_id,path=outline(geometry),expected=ids,vias=vias)
    def invoke(mode):
        with build.session(project,report) as sid:
            ready = '''const p=await eda.dmt_Project.getCurrentProjectInfo();
            if (!p || !await eda.dmt_Project.waitForReady(p.uuid,2000)) return false;
            return !!(await eda.dmt_Board.getAllBoardsInfo())[0]?.pcb;'''
            deadline = time.monotonic()+35
            while not build.cli('invoke','--session',sid,'--code',ready):
                if time.monotonic()>deadline:
                    raise RuntimeError('Timed out loading PCB')
                time.sleep(.3)
            result = build.cli('invoke','--session',sid,'--code-file',Path(__file__).with_name('pour.js'),
                               '--args',json.dumps(dict(settings,mode=mode)),'--timeout','115000')
        save(out/(mode+'.json'),result)
        print(mode, result['fills'], str(result['errors'])[:550],flush=True)
        return result
    initial = invoke('baseline')
    if initial['errors'] or initial['initialPours']:
        raise ValueError('Baseline not clean')
    settings['projectId'] = initial['project']
    angles = {r:v['angle'] for r,v in parts.items()}
    report['formatted'] = {p.name:format_project(p,angles) for p in [sch,pcb]}
    invoke('apply')
    check = invoke('reopen')
    report['removed'] = len(ids)
    report['vias_mm'] = vias
    report['fills'] = check['fills']
    if len(check['vias']) != len(vias):
        raise ValueError('Ground via count changed')
    placed,final = verify.pcb_contents(pcb)
    if placed!=parts or frozen(geometry)!=frozen(final):
        raise ValueError('Frozen geometry changed')
    if any(g['lines'] or g['arcs'] or g['polys'] for g in check['after']):
        raise ValueError('GND traces remain')
    if (sorted(z['layer'] for z in check['fills'])!=[1,2] or any(z['islands'] or not z['count']
            or z['method']!='solid' or z['net']!='GND' for z in check['fills'])):
        raise ValueError('Pour check failed')
    if check['errors']:
        raise ValueError('Review reopened DRC')
    build.export(project,out,report)
    verify_v1(out,baseline['sourceMm'],report.setdefault('verified',{}),report['errors'])
    build.TOOLS['export_file'](build.run_editor(project,'schematic-preview',report),out/'schematic.png')
    if report['errors'] or not all(s['closed'] for s in report['sessions']):
        raise ValueError('Verification failed')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--vias',type=json.loads,default=[
        [113.6,92.1], [122.1,95.85], [125.5,94.9], [133,90.35], [132.5,95.9]])
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    report = {'sessions':[],'errors':[],'passed':False,'source':digest()}
    try:
        run(out,args.vias,report)
        if digest()!=report['source']:
            raise ValueError('Source changed while running')
        report['passed'] = True
    except Exception as exc:
        report['errors'].append(str(exc))
        raise
    finally:
        save(out/'finish.json',report)
