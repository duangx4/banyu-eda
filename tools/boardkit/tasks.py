'''Versioned handoff between a local user, a delegating agent and the OMP designer.'''
from datetime import datetime, timezone
from hashlib import sha256
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from . import intake, wish
from .design import require
from .native import RUNS, load, save
from .operations import checked_run


def local(name,prefix):
    require(isinstance(name,str) and re.fullmatch(re.escape(prefix)+r'[a-z0-9_]{8,32}',name),'无效任务编号')
    path = RUNS/name
    require(path.resolve()==RUNS.resolve()/name and path.is_dir(),'找不到本机任务')
    return path


def record(state, status, **changes):
    folder = local(state['id'],'task-')
    new = dict(state,**changes)
    new.update(revision=state['revision']+1,status=status,updated=datetime.now(timezone.utc).isoformat())
    new.pop('sha256',None)
    new['sha256'] = wish.digest(new)
    # Publish a complete file without replacement. Two writers on the same revision cannot both win.
    with NamedTemporaryFile(dir=folder,delete=False) as tmp:
        path = Path(tmp.name)
    try:
        save(path,new)
        os.link(path,folder/f"{new['revision']:08}.json")
    except FileExistsError:
        raise ValueError('版本已变化，请先查询任务') from None
    finally:
        path.unlink(missing_ok=True)
    return new


def current(task,revision=None):
    folder = local(task,'task-')
    last = max(folder.glob('[0-9]'*8+'.json'),default=None)
    require(last is not None and last.resolve().parent==folder.resolve(),'任务记录不完整')
    state = load(last)
    key = state.pop('sha256')
    require(key==wish.digest(state) and state['id']==task and state['revision']==int(last.stem),'任务记录已变化')
    require(revision is None or (type(revision) is int and state['revision']==revision),'版本已变化，请先查询任务')
    return dict(state,sha256=key)


def submit(request,channel):
    require(isinstance(request,str) and 0<len(request.strip())<=1500,'请输入设计用途')
    task = 'task-'+uuid4().hex[:16]
    (RUNS/task).mkdir(parents=True)
    state = dict(id=task,revision=0,channel=channel,request=request,answers={},sources={})
    return assess(state)


def assess(state):
    questions,conflicts = intake.issues(state['answers'],state['request'])
    status = 'conflict' if conflicts else 'clarify' if questions else 'ready'
    return record(state,status,questions=questions,conflicts=conflicts)


def answer(task,revision,answers,source):
    state = current(task,revision)
    require('parent' not in state,'入口变更请从原任务重新发起改版')
    require(state['status'] not in ('planning','building'),'任务正在执行')
    require(isinstance(source,str) and 0<len(source.strip())<=120,'请标明答复来源')
    require(isinstance(answers,dict) and answers and answers.keys()<=intake.QUESTIONS.keys(),'答复字段缺失或未知')
    for key,value in answers.items():
        require(type(value) in (str,float,int) and len(str(value))<=80,'无效的答复值')
        state['answers'][key] = value
        state['sources'][key] = dict(source=source,revision=revision+1)
    # A new answer always supersedes the old plan, including a previously verified delivery.
    for name in ('proposal','approval','outcome','error','modelQuestion','planning'):
        state.pop(name,None)
    return assess(state)


def ready(state):
    require(intake.issues(state['answers'],state['request'])==([],{}),'关键条件待补充或矛盾')
    return intake.brief(state['answers'])


def run_model(bun,state,proposal=None):
    facts = state['answers']
    request = ready(state)
    log = wish.run(bun,request,proposal is not None,facts=facts,approved=proposal)
    require(log['model']==wish.MODEL and log['omp']=='19.6.0' and log['inputSha256']==wish.digest(request)
            and log['interfaceSha256']==wish.digest(facts) and log['sourceSha256']==wish.digest(wish.implementation()),
            '模型、题面、接口表或程序不符')
    return log


def summary(log):
    result = {key:log[key] for key in ('session','model','omp','tools','elapsedSec','status')}
    if 'continuedAfter' in log:
        result['continuedAfter'] = log['continuedAfter']
    return result


def propose(state,plan):
    data = intake.design(plan,state['answers'])
    binding = dict(id=state['id'],revision=state['revision']+1,request=state['request'],
                   answers=state['answers'],sources=state['sources'],plan=plan,
                   designSha256=wish.digest(data),sourceSha256=wish.digest(wish.implementation()),
                   interface=intake.interface(data,state['answers']))
    return dict(binding,code=wish.digest(binding))


def plan(task,revision,bun):
    state = current(task,revision)
    require('parent' not in state,'入口变更不允许重新选择模块')
    require(state['status'] in ('ready','blocked','awaiting_confirmation'),'当前条件不允许规划')
    ready(state)
    for key in ('proposal','approval','outcome','error','modelQuestion','planning'):
        state.pop(key,None)
    state = record(state,'planning')
    try:
        log = run_model(bun,state)
        state['planning'] = summary(log)
        if log['status']=='clarify':
            return record(state,'clarify',modelQuestion=log['question'])
        require(log['status']=='planned' and log['attempts']==[],'规划未完成或产生未授权试建')
        proposal = propose(state,log['plan'])
        folder = local(log['session'],'wish-')
        require(wish.digest(load(folder/'design.json'))==proposal['designSha256'],'模型方案和本机复算不一致')
        return record(state,'awaiting_confirmation',proposal=proposal)
    except Exception as error:
        record(state,'blocked',error=str(error)[:300])
        raise


def approved_plan(state,code):
    require(state['status']=='awaiting_confirmation','该任务没有可执行的待确认方案')
    ready(state)
    proposal = state['proposal']
    if 'parent' in state:
        check = inlet_proposal(state)
    else:
        check = propose(dict(state,revision=state['revision']-1),proposal['plan'])
    require(proposal==check and code==check['code'],'答复、程序或确认编号已变化，请重新规划')
    return proposal


def build(task,revision,code,bun,*,source):
    state = current(task,revision)
    proposal = approved_plan(state,code)
    state = record(state,'building',approval=dict(source=source,code=code,revision=revision))
    try:
        if 'parent' in state:
            from .inlet import execute
            outcome = execute(parent_folder(state),proposal['inlet'],state['limits'])
            state['outcome'] = outcome
            outcome['checks'] = verify(state)
            return record(state,'verified')
        log = run_model(bun,state,proposal)
        outcome = dict(summary(log),attempts=len(log['attempts']))
        if log['status']!='verified':
            return record(state,'blocked',outcome=outcome,error=log.get('question') or log.get('reason')
                          or log.get('issue') or '未完成复验')
        item = log['attempts'][-1]
        outcome.update(folder=item['folder'],review=item['review'],archiveSha256=item['archiveSha256'])
        state['outcome'] = outcome
        outcome['checks'] = verify(state)
        return record(state,'verified')
    except Exception as error:
        record(state,'blocked',error=str(error)[:300])
        raise


def parent_folder(state):
    parent = state['parent']
    baseline = current(parent['id'],parent['revision'])
    require('parent' not in baseline and baseline['status']=='verified' and baseline['sha256']==parent['sha256'],
            '原版任务已变化')
    require(verify(baseline)==baseline['outcome']['checks'],'原版未通过复核')
    return local(baseline['outcome']['folder'],'boardkit-')


def inlet_proposal(state):
    from .inlet import preview
    base = parent_folder(state)
    plan,data,_ = preview(base,state['limits'])
    table = intake.interface(data,state['answers'])
    table['risks'].append('12 V 输入走线加长，线束长度、回流路径、压降和抗干扰需实物复核。')
    binding = dict(id=state['id'],revision=1,parent=state['parent'],limits=state['limits'],
                   answers=state['answers'],sources=state['sources'],inlet=plan,
                   sourceSha256=wish.digest(wish.implementation()),interface=table)
    return dict(binding,code=wish.digest(binding))


def revise(task,revision,limits,source,channel):
    from .inlet import constraints
    original = current(task,revision)
    require(original['status']=='verified' and 'parent' not in original,'请从已复验的首版发起改版')
    require(isinstance(source,str) and 0<len(source.strip())<=120,'请提供新的机械条件来源')
    constraints(original['answers'],limits)
    parent = dict(id=task,revision=revision,sha256=original['sha256'])
    child = 'task-'+uuid4().hex[:16]
    answers = dict(original['answers'],side=limits['side'],freeMm=limits['freeMm'])
    sources = dict(original['sources'])
    for key in limits:
        sources[key] = dict(source=source,revision=1)
    state = dict(id=child,revision=0,channel=channel,request='仅将电源入口换边，保持线束、板框和排针',
                 parent=parent,limits=limits,answers=answers,sources=sources)
    proposal = inlet_proposal(state)
    (RUNS/child).mkdir()
    return record(state,'awaiting_confirmation',proposal=proposal)


def check_session(state,data):
    outcome,proposal = state['outcome'],state['proposal']
    log = load(local(outcome['session'],'wish-')/'session.json')
    require(log['status']=='verified' and log['build'] is True and log['model']==wish.MODEL and
            log['sourceSha256']==proposal['sourceSha256'] and log['approvedDesignSha256']==proposal['designSha256']
            and log['interfaceSha256']==wish.digest(state['answers']) and log['inputSha256']==wish.digest(ready(state))
            and log['plan']==proposal['plan'] and log['tools']==outcome['tools'],'试建记录不匹配')
    item = log['attempts'][-1]
    intake.check_scope(data,proposal,state['answers'])
    require(item['folder']==outcome['folder'] and item['review']==outcome['review'] and
            item['design']==wish.digest(data) and item['archiveSha256']==outcome['archiveSha256'],'候选记录不符')


def verify(state,*,with_report=False):
    from .delivery import snapshot
    outcome,proposal = state['outcome'],state['proposal']
    binding = {k:v for k,v in proposal.items() if k!='code'}
    require(wish.digest(binding)==proposal['code']==state['approval']['code'] and state['id']==proposal['id']
            and state['approval']['revision']==proposal['revision'] and state['answers']==proposal['answers']
            and state['sources']==proposal['sources'],'确认记录不匹配')
    folder = local(outcome['folder'],'boardkit-')
    data,board,_,run = checked_run(folder)
    report = None
    if 'parent' in state:
        from .inlet import retained
        require(state['parent']==proposal['parent'] and state['limits']==proposal['limits'],'改版条件已变化')
        report = retained(parent_folder(state),folder,proposal['inlet'],state['limits'])
        require(outcome['retained']==run['retained'],'改版差异记录不符')
    else:
        check_session(state,data)
    page = local(outcome['review'],data['name']+'-review-')
    require(run['archiveSha256']==outcome['archiveSha256']
            and sha256((page/run['archive']).read_bytes()).hexdigest()==run['archiveSha256']
            and snapshot(page/data['name'])==run['files'],'交付工程或归档已变化')
    for name in ('BOM.csv','pinout.csv','checks.json','Gerber.zip','integrity.json','assembly.png','silk.png','sheet.png'):
        require((page/name).read_bytes()==(folder/name).read_bytes(),'评审文件已变化 '+name)
    require((page/'index.html').is_file() and run['sessionsClosed']==(3 if 'parent' in state else 8),
            '缺少评审页或会话未关闭')
    checks = run['checks']
    require(checks['breakout']['pins']==48 and checks['terminalMarks']==5 and checks['spacing']['status']=='clear'
            and checks['strictDrc']==checks['erc']==0 and checks['groups']==8,'工程检查不全')
    require([round(v,4) for v in board.edge.bounds]==[0,0,*data['size']],'板框不符')
    for ref,expected in proposal['interface']['connectors'].items():
        part = board.describe(board.parts[ref])
        require([round(part[k],4) for k in ('xMm','yMm')]==expected['xyMm'] and part['angle']==expected['angle']
                and {p['pin']:p['net'] for p in part['pads']}==expected['pins'],'接口位置、角度或针序不符 '+ref)
    summary = dict(wish.verified_result(checks),pads=checks['pads'],tracks=checks['tracks'],vias=checks['vias'])
    return (summary,report) if with_report else summary


def result(task):
    state = current(task)
    require(state['status']=='verified','当前版本还没有通过复验的交付物')
    outcome = state['outcome']
    checks,report = verify(state,with_report=True)
    require(checks==outcome['checks'] and current(task)['sha256']==state['sha256'],'结果或任务已变化')
    page = 'native-replay/'+outcome['review']+'/'
    return dict(id=task,revision=state['revision'],status='verified',checks=outcome['checks'],
                retained=report,
                archiveSha256=outcome['archiveSha256'],risks=state['proposal']['interface']['risks'],
                files={name:page+name for name in ('index.html','BanyuWish/BanyuWish.eprj3','BOM.csv','pinout.csv',
                                                   'checks.json','BanyuWish-review.zip')})
