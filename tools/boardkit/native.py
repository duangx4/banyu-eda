'''Native project stages. Generated files and failed attempts stay under native-replay.'''
import json
from pathlib import Path
import runpy
from tempfile import mkdtemp

from .design import analyze, breakout_rows, check_devices, require, sheet, validate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNS = ROOT/'native-replay'
CLI = runpy.run_path(str(ROOT/'practice/555-native/cli.py'))
load, save = CLI['load'], CLI['save']


def format_page(path, positions):
    # In 4.1.128 a wire can be named but its visible label still needs positioning after save.
    lines = path.read_bytes().splitlines(keepends=True)
    doc = None
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        header, raw = line.rstrip().removesuffix(b'|').split(b'||', 1)
        kind = json.loads(header)['type']
        if not raw:
            continue
        row = json.loads(raw)
        if kind == 'DOCHEAD':
            doc = row['docType']
        if doc != 'SCH_PAGE' or kind != 'ATTR':
            continue
        parent, key = row['parentId'], row['key']
        if key == 'NET' and parent in positions['labels']:
            x, y, align = positions['labels'][parent]
            row.update(x=x, y=y, align=align, rotation=0, fontSize=7, valueVisible=True)
        elif key in ('Designator','Name') and parent in positions['ids']:
            ref, x, y = positions['ids'][parent]
            if key == 'Designator':
                require(row['value'] == ref, '位号改变 '+ref)
                row.update(x=x, y=y, align='CENTER_BOTTOM', rotation=0, fontSize=8, valueVisible=True)
            else:
                row.update(valueVisible=False)
        else:
            continue
        lines[i] = header+b'||'+json.dumps(row,ensure_ascii=False,separators=(',',':')).encode()+b'|\n'
    path.write_bytes(b''.join(lines))


def normalize(path, inset=None):
    # Restore missing presentation defaults from the 4.1.128 serializer. No electrical edits.
    doc, canvas, rows = None, None, []
    inset = inset or {}
    changed = set()
    for line in path.read_bytes().splitlines():
        if not line.strip():
            continue
        header, raw = line.removesuffix(b'|').split(b'||',1)
        kind = json.loads(header)['type']
        if kind == 'DOCHEAD':
            doc = json.loads(raw)['docType']
            footprint = None
        if doc == 'FOOTPRINT' and kind == 'META':
            footprint = json.loads(raw)['title']
        if doc == 'FOOTPRINT' and footprint in inset and kind == 'POLY' and raw:
            poly = json.loads(raw)
            points = poly['path']
            if poly['layerId'] == 3 and len(points) >= 11 and points[2] == 'L' and all(
                    isinstance(n,(int,float)) for n in points[:2]+points[3:]):
                # Opt-in only, for a centred rectangular body outline. Keep polarity marks intact.
                amount = inset[footprint]/.0254
                require(0 < amount <= 10 and min(abs(n) for n in points[:2]+points[3:]) > amount,'丝印轮廓不适配')
                poly['path'] = [n if n == 'L' else round(n-amount if n > 0 else n+amount,4) for n in points]
                raw = json.dumps(poly,separators=(',',':')).encode()
                changed.add(footprint)
        if doc == 'SCH_PAGE' and kind == 'META':
            canvas = len(rows)+1
        if doc == 'SCH_PAGE' and kind == 'CANVAS':
            canvas = None
        if raw and doc in ('SCH_PAGE','PCB') and kind in ('ATTR','TEXT','PREFERENCE','PRIMITIVE'):
            obj = json.loads(raw)
            if kind == 'ATTR' and obj['key'] == 'NO_CONNECT':
                for k in ('keyVisible','valueVisible','rotation','color','fillColor','fontSize',
                          'fontWeight','fontFamily','underline','italic','align'):
                    obj.setdefault(k,None)
            if kind == 'TEXT':
                obj.setdefault('strikeout',False)
            if kind == 'PREFERENCE':
                obj.setdefault('preferenceConfig','')
            if kind == 'PRIMITIVE':
                obj.setdefault('display',True)
            raw = json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()
        rows.append(header+b'||'+raw)
    if canvas:
        rows.insert(canvas,b'||'.join(json.dumps(o,separators=(',',':')).encode() for o in
                      (dict(type='CANVAS',ticket=5,id='CANVAS'),dict(originX=0,originY=0,yAxisDirection='up'))))
    require(changed == inset.keys(),'未找到指定丝印轮廓')
    path.write_bytes(b'|\n'.join(rows)+b'|\n')
    result = CLI['cli']('format','validate','--file',path)['summary']
    require(not result['error'] and not result['warning'], '原生格式校验失败 '+str(result))
    return result


class ScratchProject:
    def __init__(self, name):
        RUNS.mkdir(exist_ok=True)
        self.folder = Path(mkdtemp(dir=RUNS,prefix='boardkit-')).resolve()
        self.root = self.folder/name
        self.project = self.root/(name+'.eprj3')
        self.log = dict(passed=False, stages=[])
        self.ids = {}

    def stage(self, phase, out=None, project=None, **args):
        out = out or self.folder
        require(not (out/(phase+'-session.json')).exists(), '同一次任务禁止重复执行 '+phase)
        print(self.folder.name, phase, flush=True)
        self.log.update(current=phase)
        save(self.folder/'run.json',self.log)
        result = CLI['run_stage'](out,project or self.project,HERE/'editor.js',phase,dict(self.ids,**args),ready_timeout=40)
        session, = load(out/(phase+'-session.json'))['sessions']
        require(session['closed'] is True, '会话未关闭')
        self.log['stages'].append(phase)
        save(self.folder/'run.json',self.log)
        return result

    def new(self):
        self.root.mkdir()
        profile = {k:{} for k in ('boards','schematics','sheets','pcbs','panels','blockSymbols','simSchematics','simulations')}
        save(self.project,dict(name=self.root.name,format='folder',ticket=1,g_ticket=1,boards=[],
                               config={'defaultSheet':'','settings':{}},profile=profile))
        self.stage('init')
        self.pair()

    def pair(self):
        profile = load(self.project)['profile']
        board, = profile['boards']
        pcb, = profile['pcbs'].values()
        page, = profile['sheets'].values()
        sch, = profile['schematics'].values()
        require(pcb['board'] == sch['board'] == board and page['schematic_uuid'] == sch['uuid'], '板卡配对不符')
        self.ids = dict(pcbId=pcb['uuid'],sheetId=page['uuid'])
        self.pcb = self.root/'pcb'/(pcb['title']+'.epcb2')
        self.page = self.root/'sch'/sch['name']/(page['title']+'.esch2')

class Job(ScratchProject):
    def __init__(self, data):
        validate(data)
        self.data = data
        self.analysis = analyze(data)
        self.spec = sheet(data)
        super().__init__(data['name'])
        self.log['analysis'] = self.analysis
        save(self.folder/'design.json',data)
        save(self.folder/'run.json',self.log)

    def schematic(self):
        placed = self.stage('devices',catalog=self.spec['catalog'])
        check_devices(self.spec, placed)
        for ref, pin_names in self.data.get('pinNames', {}).items():
            found = {str(n):name for n,name,*_ in placed['parts'][ref]['pins']}
            require(all(found[k] == v for k,v in pin_names.items()), '引脚功能不符 '+ref)
        positions = self.stage('wire',**self.spec)
        format_page(self.page,positions)
        synced = self.stage('sync')
        self.check_layout(synced)

    def check_layout(self, actual):
        require(actual.keys() == self.spec['expected'].keys(), '同步器件不一致')
        for ref, part in actual.items():
            target = self.spec['catalog'][ref]
            require(part['footprint'] == target['footprint'] and part['code'] == target['code'] and part['model'],
                    '同步器件物料异常 '+ref)
            expected = self.spec['expected'][ref]
            require({str(p[0]) for p in part['pads']} == expected.keys(), '焊盘号不匹配 '+ref)
            for pin, net, *_ in part['pads']:
                require(net == expected[str(pin)],f'{ref}.{pin} 应为 {expected[str(pin)]} 实际为 {net}')

    def place(self):
        from .delivery import Layout, check_spacing
        loc = {r:p[2:] for r,p in self.data['parts'].items()}
        legends = list(self.data.get('legends',[]))
        legends.extend([text,x,y,28] for _,_,_,text,x,y in self.data.get('terminalMarks',[]))
        legends.extend([p['label'],p['textXmm'],p['textYmm'],p['sizeMil'],p['angle']]
                       for p in breakout_rows(self.data,self.spec['expected']))
        result = self.stage('placeboard',loc=loc,size=self.data['size'],keepouts=self.data.get('keepouts',[]),
                            refs=self.data.get('refs',{}),legends=legends)
        self.check_layout(result['all'])
        self.log['placementSpacing'] = check_spacing(Layout(self.pcb),self.data,self.folder/'placement-spacing.json')
        require(all(g['name'] == 'Connection Error' for g in result['errors']), '存在布局冲突，见 placeboard.json')
        return result

    def copper(self, previous=None, only=None):
        from .router import Router, optimize_routes
        actual = load(self.folder/'placeboard.json')['all']
        route = Router(self.data,actual).route(previous, only)
        route,self.log['routingReview'] = optimize_routes(self.data,actual,route,only)
        save(self.folder/'routing.json',route)
        result = self.stage('copper',**route)
        # Connectivity can still be updating here. Always verify in fresh sessions.
        self.log['immediateChecks'] = [e['name'] for e in result['errors']]
        self.log['format'] = {self.page.name:normalize(self.page),self.pcb.name:normalize(self.pcb,self.data.get('silkInset'))}
        return route
