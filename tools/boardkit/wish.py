'''OMP 设计会话。默认只规划，--build 允许有界试建独立的本机工程。'''
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import mkdtemp
from time import monotonic

from .assembly import check_request, compose, supply_chain
from .design import analyze, breakout_rows, require
from .native import CLI, Job, ROOT, RUNS, load, save
from .router import RouteError, Router, MIL, pads

MODEL = 'deepseek-v4.1-flash'
ATTEMPTS = 4
END = {'planned','clarify','verified','blocked'}


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def implementation():
    kit = Path(__file__).resolve().parent
    omp = ROOT/'experiments/omp-base'
    paths = [*kit.glob('*.py'),kit/'library.toml',kit/'editor.js',ROOT/'tools/editor-common.js',
             ROOT/'tools/verify-cli.py',ROOT/'practice/555-native/cli.py',ROOT/'banyu.ps1',
             kit/'review.html',kit/'icons.svg',
             *(omp/name for name in ('banyu.py','wish.mjs','session.mjs','package-lock.json',
                                     'pcb_layout.py','pcb_spacing.py','layout_edit.py'))]
    return {p.relative_to(ROOT).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths}


def disconnected(folder,ground):
    '''Map only reported detached ground objects to pads. Never guess a net from an error string.'''
    report = load(folder/'verify.json')
    groups = report['errors']
    if report['erc'] or not groups or any(g['name']!='Connection Error' for g in groups):
        return []
    failures = [entry for g in groups for net in g['list'] for entry in net['list']]
    if not failures or any(item.get('net')!=ground for item in failures):
        return []
    coords = {ref:(x,y) for ref,net,x,y,*_ in pads(report['all']) if net==ground}
    bad = set()
    for item in failures:
        point = item['pos']['x']*MIL,-item['pos']['y']*MIL
        bad.add(min(coords,key=lambda r:math.dist(coords[r],point)))
    other = sorted(coords.keys()-bad)
    if not other:
        return []
    return [[src,min(other,key=lambda dst:math.dist(coords[src],coords[dst])),2] for src in sorted(bad)]


def route_order(data,actual,net):
    # Reuse the failed candidate's measured pad geometry, never its copper.
    history = []
    seen = set()
    for _ in range(16):
        order = [net]+[n for n in data['priority'] if n!=net]
        if tuple(order) in seen:
            break
        seen.add(tuple(order))
        history.append(net)
        data['priority'] = order
        try:
            Router(data,actual).route()
            return history
        except RouteError as error:
            net = error.net
    raise ValueError('优先级搜索未找到可行解，请调整布局')


def spacing_failure(report):
    if report['missing']:
        return dict(status='blocked',issue='missing-outline',count=len(report['missing']))
    return dict(status='failed',issue='spacing',pairs=report['pairs'],actions=['separate','spread'])


def failed_layout(folder, data, record):
    from .delivery import Layout, inspect
    pcb, = (folder/data['name']/'pcb').glob('*.epcb2')
    board = Layout(pcb)
    report = inspect(board,limits=data.get('bodyGaps'))
    require(board.digest==record['pcbSha256'] and report==load(folder/'placement-spacing.json') and
            report['status']=='blocked' and spacing_failure(report)==record['result'],'间距故障已变化')
    return board,report


def separate(data, board, report):
    # Only unconnected placements in new wish candidates qualify. Keep connectors and ICs fixed.
    from .delivery import inspect
    from pcb_layout import at_position
    from .design import validate
    moves = {}
    for _ in range(6):
        if report['status']=='clear':
            break
        hit = report['limiting']
        movable = [k for k in (hit['a'],hit['b']) if k and k.startswith(('R','C')) and k not in moves
                   and not board.parts[k]['locked'] and not board.parts[k]['grouped']]
        def candidates():
            for step in range(1,17):
                for ref in movable:
                    for dx,dy in ((0,step/4),(0,-step/4),(step/4,0),(-step/4,0)):
                        trial = at_position(board.parts[ref],dx,dy,0)
                        if inspect(board,ref,trial,limits=data.get('bodyGaps'))['status']!='clear':
                            continue
                        check = board.impact(ref,trial)
                        if not check['conflicts'] and not check['lostContacts']:
                            yield ref,trial,dx,dy
        choice = next(candidates(),None)
        require(choice,'附近没有可用位置，请调整布局')
        ref,trial,dx,dy = choice
        moves[ref] = [dx,dy]
        board.parts[ref] = trial
        data['parts'][ref][2:4] = [round(trial[k],4) for k in ('xMm','yMm')]
        if ref in data.get('refs',{}):
            data['refs'][ref] = [round(v+d,4) for v,d in zip(data['refs'][ref],(dx,dy))]
        report = inspect(board,limits=data.get('bodyGaps'))
    require(report['status']=='clear','局部调整次数用尽，请调整布局')
    validate(data)
    return moves


def verified_result(checks):
    return dict(status='verified',erc=checks['erc'],strictDrc=checks['strictDrc'],
                nets=checks['nets'],parts=checks['bom'],pinLabels=checks.get('breakout',{}).get('pins',0),
                spacing=checks['spacing']['status'],outlines=checks['spacing']['checked'],
                rightOutside=checks['rightOutside'],acuteOutside=checks['acuteOutside'])


def attempt(data, record):
    from .delivery import run_job, SpacingError
    from .report import render_report
    job = Job(data)
    record['folder'] = job.folder.name
    try:
        folder,result = run_job(job)
    except RouteError as error:
        return dict(status='failed',issue='routing',net=error.net,ends=error.ends,actions=['first','spread'])
    except SpacingError as error:
        if job.log['current']!='placeboard':
            raise
        record['pcbSha256'] = sha256(job.pcb.read_bytes()).hexdigest()
        return spacing_failure(error.report)
    except ValueError:
        if (job.folder/'verify.json').exists():
            links = disconnected(job.folder,data['ground'])
            if links:
                record['links'] = links
                return dict(status='failed',issue='ground',count=len(links),actions=['bridge','spread'])
        raise
    checks = result['checks']
    page = render_report(folder)
    record.update(archiveSha256=result['archiveSha256'],review=page.parent.name)
    return verified_result(checks)


class Designer:
    def __init__(self,request,build,folder,*,facts=None,approved=None):
        self.folder = folder
        self.request = request
        self.build = build
        self.plan = {}
        self.data = None
        self.failure = None
        self.attempts = []
        self.finished = None
        self.facts = facts
        self.approved = approved
        if approved is not None:
            from .intake import design
            require(build and facts,'续建需要已确认的接口表')
            self.plan = deepcopy(approved['plan'])
            self.data = design(self.plan,facts)
            require(digest(self.data)==approved['designSha256'],'确认后的设计已变化')

    def call(self,name,args):
        require(not self.finished, '任务已结束')
        if self.approved is not None:
            require(name in ('trial','repair','clarify'),'本次只允许试建和布线修复')
        if name=='clarify':
            return dict(status='clarify',question=args['question'][:300])
        if name in ('supply','controller','indicators','layout'):
            if name=='supply':
                supply_chain(args)
            else:
                require('supply' in self.plan, '请先选供电')
            updated = {**self.plan,name:args}
            if name=='layout':
                if self.facts is not None:
                    from .intake import design
                    data = design(updated,self.facts)
                else:
                    data = compose(updated)
                check_request(self.request,data)
                self.plan,self.data,self.failure = updated,data,None
                return dict(status='ready',mm=data['size'],parts=len(data['parts']),
                            pins=len(breakout_rows(data)),power=analyze(data)['rails'])
            self.plan,self.data,self.failure = updated,None,None
            return dict(status='selected',modules=list(self.plan.keys()))
        if name=='repair':
            return self.repair(args)
        require(name=='trial' and not args and self.data is not None,'请先完成模块与布局选择')
        require(not self.failure,'请先处理上一轮故障')
        check_request(self.request,self.data)
        if self.approved is not None:
            from .intake import check_scope
            check_scope(self.data,self.approved,self.facts)
        key = digest(self.data)
        require(key not in {a['design'] for a in self.attempts},'方案已试过，请更换参数')
        require(len(self.attempts)<ATTEMPTS,'试建次数用尽')
        save(self.folder/'design.json',self.data)
        if not self.build:
            return dict(status='planned',mm=self.data['size'],parts=len(self.data['parts']))
        record = dict(design=key)
        self.attempts.append(record)
        result = attempt(self.data,record)
        if self.approved is not None and result['status']=='failed':
            result['actions'] = [a for a in result['actions'] if a in ('first','bridge')]
            if not result['actions']:
                result.update(status='blocked',reason='需要重新规划并确认布局')
        record['result'] = result
        if result['status']=='failed':
            self.failure = result
            if len(self.attempts)>=ATTEMPTS:
                return dict(status='blocked',issue='试建次数用尽')
        return result

    def repair(self,args):
        action, net = args['action'],args['net']
        require(self.failure and action in self.failure['actions'],'修复动作与故障不符')
        require(not net if action!='first' else net==self.failure['net'],'目标网络与故障不符')
        data = deepcopy(self.data)
        if action in ('first','separate'):
            record = self.attempts[-1]
            folder = RUNS/record['folder']
            require(digest(load(folder/'design.json'))==record['design']==digest(data),'上次候选已变化')
        if action=='separate':
            record['moves'] = separate(data,*failed_layout(folder,data,record))
        elif action=='first':
            actual = load(folder/'placeboard.json')['all']
            record['promotions'] = route_order(data,actual,net)
        elif action=='bridge':
            links = data.setdefault('groundLinks',[])
            for link in self.attempts[-1]['links']:
                if link not in links:
                    links.append(link)
        elif action=='spread':
            layout = self.plan['layout']
            return self.call('layout',{**layout,'pitch':min(24,layout['pitch']+2),'margin':min(5,layout['margin']+1)})
        require(data!=self.data, '修复没有改变方案，请调整布局')
        self.data,self.failure = data,None
        return dict(status='ready',action=action)

    def step(self,name,args):
        require(not self.finished,'禁止重复执行')
        try:
            result = self.call(name,args)
        except ValueError as error:
            if name=='trial':
                raise
            result = dict(status='invalid',reason=str(error)[:150])
        if result['status'] in END:
            self.finished = result
        return result


def checked_trace(done,steps,build):
    expected = dict(model=MODEL,omp='19.6.0',tools=[step['name'] for step in steps])
    if 'continuedAfter' in done:
        position = done['continuedAfter']
        require(not build and type(position) is int and 1<=position<=min(13,len(steps)) and len(steps)+2<=16
                and steps[position-1]['result']['status'] in ('selected','ready'),'规划续问记录或轮数不符')
        expected['continuedAfter'] = position
    require(done==expected,'模型调用与本机执行不符')
    return expected


def run(bun,request,build,*,facts=None,approved=None):
    require(0<len(request.strip())<=1500,'请输入简短的公开题面')
    RUNS.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix='wish-',dir=RUNS))
    print('设计记录',folder,flush=True)
    agent = Designer(request,build,folder,facts=facts,approved=approved)
    start = monotonic()
    source = implementation()
    log = dict(request=request,build=build,attempts=agent.attempts,steps=[],status='running',
               implementation=source,sourceSha256=digest(source),inputSha256=digest(request))
    path = folder/'session.json'
    if facts is not None:
        log.update(interfaceSha256=digest(facts),session=folder.name)
    if approved is not None:
        log['approvedDesignSha256'] = approved['designSha256']
    save(path,log)
    try:
        if build:
            doctor = CLI['cli']('doctor')
            require(doctor['connected'] and doctor['versionMatch'],'嘉立创未连接或版本不符')
            log['editor'] = doctor['bridgeVersion']
        env = os.environ.copy()
        env.pop('BANYU_MODEL_API_KEY',None)
        with subprocess.Popen([bun,'--no-env-file','--no-install',str(ROOT/'experiments/omp-base/wish.mjs')],
                              cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              encoding='utf8',env=env) as proc:
            try:
                response = dict(request=request,build=build,resume=approved is not None)
                for i in range(1,17):
                    print(json.dumps(response,allow_nan=False),file=proc.stdin,flush=True)
                    line = proc.stdout.readline(8192)
                    require(line.endswith('\n'),'OMP 会话中断')
                    call = json.loads(line)
                    if 'done' in call:
                        expected = checked_trace(call['done'],log['steps'],build)
                        require(proc.wait(timeout=10)==0,'OMP 会话异常退出')
                        log.update(expected)
                        require(agent.finished,'规划续问后仍未完成设计或追问' if 'continuedAfter' in expected else '模型未完成设计或追问')
                        require(implementation()==source,'运行期间程序或器件库变化')
                        log.update(agent.finished)
                        return log
                    require(call.get('round')==i and i<16 and call.get('model')==MODEL and call.get('omp')=='19.6.0',
                            call.get('failure','模型身份、版本或轮数不符'))
                    log['steps'].append(call)
                    require(implementation()==source,'运行期间程序或器件库变化')
                    print(i,call['name'],call['args'],flush=True)
                    save(path,log)
                    response = agent.step(call['name'],call['args'])
                    call['result'] = response
                    print(response,flush=True)
                    save(path,log)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except Exception as error:
        log.update(status='error',error=str(error)[:400])
        raise
    finally:
        log.update(elapsedSec=round(monotonic()-start,2),plan=agent.plan)
        save(path,log)


def main(argv,bun):
    parser = argparse.ArgumentParser(prog='banyu.ps1 wish',description=__doc__)
    parser.add_argument('--model',required=True,choices=['deepseek'],help='OpenCode Go，发送公开题面和工具反馈，可能计费')
    parser.add_argument('--build',action='store_true',help='本机试建至多四个独立副本并复验')
    parser.add_argument('request',help='仅输入公开设计需求')
    args = parser.parse_args(argv)
    try:
        result = run(bun,args.request,args.build)
        if result['status']=='verified':
            print('本地评审',RUNS/result['attempts'][-1]['review']/'index.html')
        return int(result['status'] not in ('verified','planned'))
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        parser.exit(1,str(error)+'\n')
