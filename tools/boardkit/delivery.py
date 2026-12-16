'''Reopen the actual archive and independently check the editor exports and native copper.'''
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from math import hypot
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from shapely.geometry import LineString
from shapely.ops import unary_union

from .design import breakout_rows, require, resistance, sheet
from .fabrication import dfm, integrity, manufacturing, models
from .native import CLI, ROOT, load, save

sys.path.insert(0,str(ROOT/'experiments/omp-base'))
from layout_edit import snapshot, verify_pads
from pcb_layout import Layout, MIL
from pcb_spacing import SpacingError, inspect


def check_spacing(board, data, path=None):
    require(board.parts.keys()==data['parts'].keys(),'封装位号与设计不符')
    report = inspect(board,limits=data.get('bodyGaps'))
    if path:
        save(path,report)
    if report['status']!='clear':
        raise SpacingError(report)
    return report


def bill(path):
    raw = path.read_bytes()
    text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
    table = csv.DictReader(text.splitlines(),delimiter='\t' if '\t' in text.splitlines()[0] else ',')
    parts = {}
    for row in table:
        refs = [ref.strip() for ref in row['Designator'].split(',')]
        require(len(refs) == int(row['Quantity']), 'BOM 数量不一致')
        for ref in refs:
            require(ref and ref not in parts,'BOM 位号重复')
            parts[ref] = {k:row[k] for k in ('Manufacturer','Manufacturer Part','Supplier Part','Footprint','Value')}
    return parts


def netlist(path, spec):
    found = {}
    for item in load(path)['components'].values():
        props = item['props']
        ref = props['Designator']
        require(ref in spec['catalog'] and ref not in found,'多余或重复位号 '+ref)
        part = spec['catalog'][ref]
        require((props['Manufacturer Part'],props['Supplier Part'],props['FootprintName']) ==
                (part['mpn'],part['code'],part['footprint']), '网表物料不匹配 '+ref)
        found[ref] = {k:v['net'] for k,v in item['pinInfoMap'].items()}
    require(found == spec['expected'], '逐脚网络不匹配 '+path.name)
    return sum(len(pins) for pins in found.values())


def check_rules(result):
    detailed = result['detailed']
    if result['erc']:
        counts = Counter(item.get('rule','unknown') for item in result['erc'])
        raise ValueError('ERC 未通过 '+str(dict(counts)))
    groups = {'Clearance Error','Clearance Error in the same footprint','Physical Error',
              'Differential Pair Error','Connection Error','Netlist Error','Panel Interference','Creepage Error'}
    require(result['erc'] == [] and result['errors'] == [] and detailed['state'] == 'passed'
            and detailed['failedItems'] == detailed['totalCount'] == 0 and detailed['violations'] == []
            and {g['name'] for g in detailed['groups']} == groups
            and len(detailed['groups']) == 8 and all(g['count'] == 0 for g in detailed['groups']),
            'ERC 或严格 DRC 未通过，见编辑器报告')
    return dict(erc=0,strictDrc=0,groups=len(detailed['groups']))


def check_resistors(data, components):
    for ref, (_, ohms, _) in data.get('led',{}).items():
        require(resistance(components[ref]['Value']) == ohms, '实际 BOM 限流阻值不符 '+ref)


def copper(board):
    def mm(v):
        return round(v*MIL,4)
    lines,vias = [],[]
    for (kind, _), row in board.pcb.items():
        if kind == 'LINE' and row['layerId'] in (1,2):
            lines.append([row['netName'],row['layerId'],mm(row['startX']),-mm(row['startY']),
                          mm(row['endX']),-mm(row['endY']),mm(row['width'])])
        if kind == 'VIA':
            vias.append([row['netName'],mm(row['centerX']),-mm(row['centerY']),mm(row['holeDiameter']),mm(row['viaDiameter'])])
    return lines,vias


def group_lines(lines):
    groups = defaultdict(list)
    for net, layer, x,y,u,v,width in lines:
        # Match copper()'s 0.0001 mm grid so merging collinear diagonals stays exact.
        coords = [(round(a*10000),round(b*10000)) for a,b in ((x,y),(u,v))]
        groups[net,layer,width].append(LineString(coords))
    return {key:unary_union(value) for key,value in groups.items()}


def compare_copper(board, route):
    lines,vias = copper(board)
    planned,actual = group_lines(route['lines']),group_lines(lines)
    require(actual.keys() == planned.keys() and all(actual[k].equals(planned[k]) for k in planned), '走线几何不符')
    require(sorted(vias) == sorted([*v,route['drill'],route['via']] for v in route['vias']), '过孔不符')
    return lines, [row[:3] for row in vias]


def check_breakouts(data, board):
    rows = breakout_rows(data)
    parts = {ref:board.describe(board.parts[ref]) for ref in {r[k] for r in rows for k in ('source','header')}}
    pads = {(ref,p['pin']):p for ref,part in parts.items() for p in part['pads']}
    text = [v for (k,_),v in board.pcb.items() if k == 'STRING' and v['layerId'] == 3]
    for row in rows:
        ref,slot = row['header'],row['slot']
        src,pad = pads[row['source'],row['pin']],pads[ref,slot]
        key = ref+'.'+slot
        require(src['net'] == pad['net'] == row['net'] and pad['layer'] == 12, '引出焊盘网络或层不符 '+key)
        require(hypot(pad['xMm']-row['xMm'],pad['yMm']-row['yMm']) < .005,'引出孔位或方向不符 '+key)
        matches = [t for t in text if hypot(t['x']*MIL-row['textXmm'],-t['y']*MIL-row['textYmm']) < .005]
        require(len(matches)==1, '引出丝印缺失、重复或偏移 '+key)
        t = matches[0]
        require(t['text']==row['label'] and t['origin']=='CENTER_MIDDLE' and t['angle']%360==row['angle'] and
                not t['reverse'] and not t['mirror'] and t['fontSize']==row['sizeMil'] and t['strokeWidth']==5,
                '引出丝印内容、方向或尺寸不符 '+key)
        row.update(xMm=pad['xMm'],yMm=pad['yMm'],textXmm=round(t['x']*MIL,5),textYmm=round(-t['y']*MIL,5))
    return rows


def check_terminals(data,board):
    marks = data.get('terminalMarks',[])
    if not marks:
        return 0
    text = [v for (k,_),v in board.pcb.items() if k=='STRING' and v['layerId']==3]
    for ref,pin,net,label,x,y in marks:
        pads = board.describe(board.parts[ref])['pads']
        distances = sorted((hypot(p['xMm']-x,p['yMm']-y),p['pin'],p['net']) for p in pads)
        require(distances[0][1:]==(pin,net) and distances[0][0]<distances[1][0], '端子丝印位置与引脚不符 '+ref)
        require((label!='+' or net in data['rails']) and (label!='-' or net==data['ground']),'输入极性错误 '+ref)
        matches = [t for t in text if hypot(t['x']*MIL-x,-t['y']*MIL-y)<.005]
        require(len(matches)==1 and matches[0]['text']==label and not matches[0]['mirror'] and not matches[0]['reverse'],
                '端子丝印错误 '+ref+'.'+pin)
    return len(marks)


def pin_table(rows):
    from io import StringIO
    out = StringIO(newline='')
    table = csv.DictWriter(out,fieldnames=list(rows[0]))
    table.writeheader()
    table.writerows(rows)
    return out.getvalue().encode('utf-8-sig')


def inspect_export(folder, phase, pcb, data, route, picks):
    spec = sheet(data)
    result = load(folder/(phase+'.json'))
    checks = check_rules(result)
    components = bill(folder/'BOM.csv')
    check_resistors(data, components)
    require(components.keys() == spec['expected'].keys() == picks.keys(),'BOM 器件缺失')
    board = Layout(pcb)
    checks.update(verify_pads(board,result['all']))
    checks['spacing'] = check_spacing(board,data)
    if data.get('terminalMarks'):
        checks['terminalMarks'] = check_terminals(data,board)
    for ref, target in spec['catalog'].items():
        row, device = components[ref], result['all'][ref]
        require(row['Manufacturer Part'] == target['mpn'] and row['Supplier Part'] == target['code'] == device['code']
                and row['Footprint'] == target['footprint'] == device['footprint']
                and (not target['maker'] or target['maker'] == row['Manufacturer'])
                and device['model'].split('|')[0] == picks[ref][3], '物料、厂商或模型不符 '+ref)
        x,y,a = data['parts'][ref][2:]
        part = board.parts[ref]
        require(hypot(part['xMm']-x,part['yMm']-y) < .00001 and abs((part['angle']-a+180)%360-180) < .00001,
                '布局不符 '+ref)
    for side in ('sch','pcb'):
        checks[side+'Pins'] = netlist(folder/(side+'.json'),spec)
    if data.get('breakouts'):
        rows = check_breakouts(data,board)
        table = pin_table(rows)
        (folder/'pinout.csv').write_bytes(table)
        checks['breakout'] = dict(headers=len({r['header'] for r in rows}),pins=len(rows),sha256=sha256(table).hexdigest())
    require([round(v,4) for v in board.edge.bounds] == [0,0,*data['size']],'板框尺寸不符')
    require(sorted(z[1] for z in result['fills']) == [1,2] and
            all(n == data['ground'] and count > 0 for n,_,count in result['fills']), '地铜缺失')
    zones = Counter()
    for (kind,_),row in board.pcb.items():
        if kind == 'REGION':
            from pcb_layout import outline
            require(set(row['prohibitType']) >= {'TRACK','COMPONENT','COPPER','FILL'}, '禁布约束不符')
            zones[row['layerId'],tuple(round(v,4) for v in outline(row['path'][0]).bounds)] += 1
    expected = Counter((layer,(x,y,x+w,y+h)) for x,y,w,h in data.get('keepouts',[]) for layer in (1,2))
    require(zones == expected,'禁布区不符')
    lines,vias = compare_copper(board,route)
    signal = integrity(lines,vias)
    from .fabrication import artwork
    from shapely.geometry import Point
    _,top,bottom,_ = artwork(folder)
    for group in ('right','acute'):
        for hit in signal[group]:
            point = Point(hit['xy_mm'])
            hit['inOpening'] = any(p.covers(point) for p in (top if hit['layer']==1 else bottom))
        checks[group+'Outside'] = sum(not h['inOpening'] and not h['at_via'] for h in signal[group])
    save(folder/'integrity.json',signal)
    screen = dfm(folder,vias,route['via'],route['drill'],(folder/'silk.png',data['size']))
    save(folder/'dfm.json',screen)
    require(all(v is None or v > 0 for k,v in screen.items() if k.endswith('Mm')), '制造初筛有交叠，见 dfm.json')
    require(sum(1 for part in board.parts.values() for pad in board.pads(part) if pad[2] == 1) == screen['paste'],
            '钢网开口数与表贴焊盘数不符')
    checks.update(tracks=len(lines),vias=len(vias),nets=len({n for pins in spec['expected'].values() for n in pins.values() if n}),
                  bom=len(components),dfm=screen,physical=manufacturing(folder/'Gerber.zip'),
                  pcbSha256=board.digest,acutePairs=len(signal['acute']),rightBends=len(signal['right']))
    save(folder/'checks.json',checks)
    return checks


def deliver(job, *, inlet=False):
    folder, data = job.folder,job.data
    route = load(folder/'routing.json')
    picks = load(folder/'devices.json')['picks']
    if not (folder/'verify.json').exists():
        job.stage('verify',models=True)
    first = inspect_export(folder,'verify',job.pcb,data,route,picks)
    require(job.log['placementSpacing']==first['spacing'],'布局与导出封装净距不一致')
    faces = models(folder,data['size'])
    files = snapshot(job.root)
    name = data['name']
    archive = folder/(name+'-review.zip')
    out = folder/'reopened'
    out.mkdir()
    with ZipFile(archive,'x',ZIP_DEFLATED) as z:
        for file in files:
            z.write(job.root/file,name+'/'+file)
        for file in ('BOM.csv','Gerber.zip','sheet.png','silk.png','assembly.png','checks.json','integrity.json','design.json'):
            z.write(folder/file,'review/'+file)
        if 'breakout' in first:
            z.write(folder/'pinout.csv','review/pinout.csv')
    with ZipFile(archive) as z:
        require(not z.testzip(),'归档损坏')
        for file in files:
            z.extract(name+'/'+file,out)
    candidate = out/name
    require(snapshot(candidate) == files,'解压后原生文件不符')
    job.stage('reopen',out=out,project=candidate/job.project.name)
    second = inspect_export(out,'reopen',candidate/job.pcb.relative_to(job.root),data,route,picks)
    if 'breakout' in first:
        require((folder/'pinout.csv').read_bytes() == (out/'pinout.csv').read_bytes(),'重开后引脚表改变')
    require(snapshot(candidate) == files == snapshot(job.root),'重开后原生工程漂移')
    require(bill(folder/'BOM.csv') == bill(out/'BOM.csv') and first == second,'重开后物料、几何或制造文件变化')
    initial = ['inlet'] if inlet else ['init','devices','wire','sync','placeboard','copper']
    require(job.log['stages'] == [*initial,'verify','reopen'],'构建阶段不完整')
    for stage in job.log['stages']:
        session, = load((out if stage=='reopen' else folder)/(stage+'-session.json'))['sessions']
        require(session['closed'] is True,'编辑会话未关闭')
    job.log.update(passed=True,current='verified',archive=archive.name,archiveSha256=sha256(archive.read_bytes()).hexdigest(),
                   files=files,checks=first,modelFaces=faces,sessionsClosed=len(job.log['stages']))
    save(folder/'run.json',job.log)
    return job.log


def build(data, previous=None, only=None):
    from .native import Job
    return run_job(Job(data), previous, only)


def run_job(job, previous=None, only=None):
    try:
        job.new()
        job.schematic()
        job.place()
        job.copper(previous,only)
        report = deliver(job)
        return job.folder,report
    except Exception as error:
        job.log.update(passed=False,error=str(error))
        save(job.folder/'run.json',job.log)
        raise
