'''Shared read operations on design contracts and verified local builds.'''
from hashlib import sha256
import json
from math import dist
from zipfile import ZipFile

from .design import analyze, check_devices, connections, require, sheet, validate
from .native import load

GROUPS = {
    '工程管理': {'project':'读取工程与网络','create':'新建独立原生工程','diff':'比较设计版本'},
    '器件选型': {'search':'查找料号与封装','datasheet':'查阅手册或按订购型号解析规格书、引脚和焊盘','pinout':'核对器件引脚与封装'},
    '原理图': {'parts':'增删或替换器件','connect':'定义并核对网络','sheet':'分区排版与引脚对齐'},
    '电路分析': {'power':'逐级电流和损耗预算','calculate':'LED 限流和功耗计算','compatibility':'引脚电压和连接检查'},
    'PCB 布局': {'outline':'板框与禁布区','layout':'器件布局和焊盘','optimize':'缩短指定同网引脚的间距'},
    'PCB 布线': {'route':'双层自动布线','reroute':'指定网络局部重布','copper':'双面铺铜和过孔'},
    '工程检查': {'rules':'ERC 与严格 DRC','integrity':'线长、线宽、夹角和过孔初筛','dfm':'钻孔、钢网、丝印和阻焊初筛',
             'spacing':'装配间距，检查封装外形到其他封装、焊盘和板边的净距'},
    '工程交付': {'bom':'物料清单','gerber':'制造文件与逐层摘要','recheck':'解压重开和独立比对'},
}
CATALOG = {name:title for group in GROUPS.values() for name,title in group.items()}


def changes(a,b):
    result = {}
    for field in sorted(a.keys()|b.keys()):
        old,new = a.get(field),b.get(field)
        if old == new:
            continue
        if isinstance(old,dict) and isinstance(new,dict):
            result[field] = {k:dict(before=old.get(k),after=new.get(k)) for k in sorted(old.keys()|new.keys())
                             if old.get(k) != new.get(k)}
        else:
            result[field] = dict(before=old,after=new)
    return result


def checked_run(folder):
    from .delivery import snapshot, manufacturing, bill, compare_copper, Layout, check_resistors, check_rules, netlist
    info = load(folder/'run.json')
    require(info['passed'] is True and info['current'] == 'verified','仅接受已验收的工程')
    data = load(folder/'design.json')
    validate(data)
    require(analyze(data) == info['analysis'], '设计预算已变化')
    root = folder/data['name']
    archive = folder/(data['name']+'-review.zip')
    require(sha256(archive.read_bytes()).hexdigest() == info['archiveSha256'], '评审包摘要改变')
    with ZipFile(archive) as z:
        require(json.loads(z.read('review/design.json')) == data and json.loads(z.read('review/checks.json')) == info['checks'],
                '输入或检查报告已变化')
        for name in ('BOM.csv','Gerber.zip','integrity.json'):
            require(z.read('review/'+name) == (folder/name).read_bytes(),'导出文件已变化 '+name)
        for name, digest in info['files'].items():
            require(sha256(z.read(data['name']+'/'+name)).hexdigest() == digest,'归档原生文件变化 '+name)
    require(snapshot(root) == info['files'] == snapshot(folder/'reopened'/data['name']),'工程文件已变化')
    spec = sheet(data)
    for output,stage in ((folder,'verify'),(folder/'reopened','reopen')):
        require(load(output/'checks.json') == info['checks'], '验收记录与重开结果不符')
        check_rules(load(output/(stage+'.json')))
        for side in ('sch','pcb'):
            netlist(output/(side+'.json'),spec)
    check_resistors(data,bill(folder/'BOM.csv'))
    require(manufacturing(folder/'reopened/Gerber.zip') == info['checks']['physical'] and
            bill(folder/'BOM.csv') == bill(folder/'reopened/BOM.csv'),'复验数据漂移')
    path, = root.glob('pcb/*.epcb2')
    board = Layout(path)
    from pcb_spacing import inspect
    if 'spacing' in info['checks']:
        spacing = inspect(board,limits=data.get('bodyGaps'))
        require(spacing == info['checks']['spacing'] == info.get('placementSpacing') == load(folder/'placement-spacing.json'),
                '封装轮廓或间距规则与验收记录不符')
        require(spacing['status']=='clear','装配间距复算未通过')
    else:
        require('bodyGaps' not in data,'缺少装配间距验收记录')
    route = load(folder/'routing.json')
    require(board.digest == info['checks']['pcbSha256'] and data['ground'] == route['ground'],'PCB 或地网变化')
    compare_copper(board,route)
    if data.get('terminalMarks'):
        from .delivery import check_terminals
        require(check_terminals(data,board)==info['checks']['terminalMarks'],'端子标记变化')
    if data.get('breakouts'):
        from .delivery import check_breakouts, pin_table
        table = pin_table(check_breakouts(data,board))
        with ZipFile(archive) as z:
            require(z.read('review/pinout.csv') == table == (folder/'pinout.csv').read_bytes() ==
                    (folder/'reopened/pinout.csv').read_bytes() and
                    sha256(table).hexdigest() == info['checks']['breakout']['sha256'], '排针表与原生工程不符')
    return data,board,route,info


def local_plan(previous, data, nets):
    original, _, route, _ = previous
    require(set(changes(original,data)) <= {'widths','priority'}, '局部重布仅接受相同布局、网络和孔径')
    changed = changes(original,data).get('widths',{})
    valid = {n for row in connections(original).values() for n in row.values() if n}
    require(nets and set(nets) <= valid and set(changed) <= set(nets),'重布网络与线宽变更范围不符')
    return route


def find_text(pdf, keyword):
    from pypdf import PdfReader
    require(keyword and pdf.suffix.lower()=='.pdf' and pdf.stat().st_size < 50000000,'需要本机 PDF 与检索词')
    pages = []
    for page, obj in enumerate(PdfReader(pdf).pages, 1):
        text = ' '.join(obj.extract_text().split())
        at = text.casefold().find(keyword.casefold())
        if at >= 0:
            pages.append(dict(page=page,context=text[max(0,at-60):at+len(keyword)+100]))
        if len(pages) == 10:
            break
    return dict(sha256=sha256(pdf.read_bytes()).hexdigest(),matches=pages)


def closer(board, pair):
    from pcb_layout import at_position
    from shapely.ops import unary_union
    from shapely.geometry import box
    def pad(key):
        ref,pin = key.split('.')
        part = board.parts[ref]
        row, = [p for p in board.pads(part) if p[0] == pin]
        return ref,row[1],row[3].centroid.coords[0]
    ref, net, start = pad(pair[0])
    other, signal, end = pad(pair[1])
    require(net and net == signal and ref != other,'需要两个不同器件的同网焊盘')
    part = board.parts[ref]
    before = dist(start,end)
    require(before > .001,'焊盘重叠')
    occupied = unary_union([box(*unary_union([p[3] for p in board.pads(component)]).bounds)
                            for name, component in board.parts.items() if name != ref])
    best = None
    for step in (2,1,.5,.25,.1,.05):
        if step >= before:
            continue
        dx,dy = (round((b-a)*step/before,5) for a,b in zip(start,end))
        trial = at_position(part,dx,dy,0)
        bounds = box(*unary_union([p[3] for p in board.pads(trial)]).bounds)
        if bounds.distance(occupied) < .25:
            continue
        check = board.impact(ref,trial)
        if check['lostContacts'] or check['conflicts'] or check['spacing']['status']!='clear':
            continue
        best = dict(ref=ref,dxMm=dx,dyMm=dy,afterMm=round(dist((start[0]+dx,start[1]+dy),end),5))
        break
    return dict(beforeMm=round(before,5),candidate=best,scope='已检查封装平面净距，需复核插拔与实际走线')


class Toolbox:
    def __init__(self, data, folder=None, *, base=None, keyword='', pdf=None, pair=None, nets=None,mpn=None):
        self.data, self.folder, self.base = data,folder,base
        self.mpn = mpn
        self.keyword, self.pdf, self.pair, self.nets = keyword,pdf,pair,nets
        self.spec = sheet(data)
        self.previous = None
        self.options = {'project','search','datasheet','parts','connect','sheet','power','calculate','compatibility','outline','layout'}
        if base:
            self.options.add('diff')
        if folder:
            self.previous = checked_run(folder)
            self.original,self.board,self.route,self.report = self.previous
            if nets:
                local_plan(self.previous,data,nets)
                self.options.add('reroute')
            if self.original == data:
                self.options.update(('pinout','route','copper','rules','integrity','dfm','spacing','bom','gerber','recheck'))
                if pair:
                    self.options.add('optimize')

    def read(self,name):
        require(name in self.options,'此输入不支持 '+name)
        data,folder,spec = self.data,self.folder,self.spec
        if name == 'project':
            return dict(name=data['name'],parts=len(data['parts']),size=data['size'],ground=data['ground'])
        if name == 'diff':
            return changes(self.base,data)
        if name == 'search':
            return {k:v for k,v in data['devices'].items() if self.keyword.casefold() in ' '.join([k,*v]).casefold()}
        if name == 'datasheet':
            if self.mpn:
                from .datasheet import extract
                return extract(self.pdf,self.mpn)
            return find_text(self.pdf,self.keyword) if self.pdf else data.get('datasheets',{})
        if name == 'parts':
            return data['parts']
        if name == 'connect':
            return spec['expected']
        if name == 'sheet':
            return dict(panels=spec['panels'],symbols=spec['catalog'])
        if name in ('power','calculate','compatibility'):
            return analyze(data)[{'power':'rails','calculate':'led','compatibility':'checkedVoltages'}[name]]
        if name == 'outline':
            return dict(size=data['size'],keepouts=data.get('keepouts',[]))
        if name == 'layout':
            if self.previous and self.original == data:
                return self.board.inventory()
            return {ref:part[2:] for ref,part in data['parts'].items()}
        if name == 'pinout':
            actual = load(folder/'devices.json')
            check_devices(spec,actual)
            return {ref:part['pins'] for ref,part in actual['parts'].items()}
        if name == 'optimize':
            return closer(self.board,self.pair)
        if name == 'reroute':
            from .router import Router
            from .delivery import verify_pads
            actual = load(folder/'placeboard.json')['all']
            verify_pads(self.board,actual)
            return Router(data,actual).route(self.route,self.nets)
        if name == 'route':
            from .delivery import copper
            return copper(self.board)[0]
        if name == 'copper':
            return {k:v for k,v in self.route.items() if k!='lines'}
        if name == 'rules':
            from .delivery import check_rules
            return check_rules(load(folder/'reopened/reopen.json'))
        if name == 'integrity':
            return load(folder/'integrity.json')
        if name == 'dfm':
            return self.report['checks']['dfm']
        if name == 'spacing':
            from pcb_spacing import inspect
            return inspect(self.board,limits=data.get('bodyGaps'))
        if name == 'bom':
            from .delivery import bill
            return bill(folder/'BOM.csv')
        if name == 'gerber':
            return self.report['checks']['physical']
        if name == 'recheck':
            return self.report['checks']
        raise ValueError('未知工具 '+name)
