'''离线复算一次已交付 wish 的工具选择、设计快照、故障与重开结果。'''
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tools.boardkit.delivery import snapshot
from tools.boardkit.operations import checked_run
from tools.boardkit.wish import (ATTEMPTS, MODEL, RUNS, Designer, RouteError, Router, check_request,
                                digest, disconnected, failed_layout, implementation, load, require, verified_result)


def local(name, prefix):
    path = (RUNS/name).resolve()
    require(re.fullmatch(re.escape(prefix)+r'[a-z0-9_]+',name) and path.parent==RUNS.resolve(), '目录不是独立的本机任务')
    return path


def recheck(name):
    root = local(name,'wish-')
    log = load(root/'session.json')
    steps,attempts = log['steps'],log['attempts']
    require(log['status']=='verified' and log['build'] is True and log['model']==MODEL and log['omp']=='19.6.0',
            '只复核模型和版本匹配的已验收任务')
    require(log['implementation']==implementation() and log['sourceSha256']==digest(log['implementation'])
            and log['inputSha256']==digest(log['request']), '工具版本或题面已变更')
    require(1<=len(attempts)<=ATTEMPTS and len(steps)<16 and len({r['folder'] for r in attempts})==len(attempts)
            and log['tools']==[s['name'] for s in steps] and log['tools'].count('trial')==len(attempts)
            and steps[-1]['name']=='trial', '工具轨迹不完整')
    agent = Designer(log['request'],False,root)
    for i,step in enumerate(steps,1):
        require(step['round']==i and step['model']==MODEL and step['omp']==log['omp'],'模型身份或轮次不符')
        if step['name']!='trial':
            require(agent.step(step['name'],step['args'])==step['result'],'工具返回与复算结果不符')
            continue
        entry = deepcopy(attempts[len(agent.attempts)])
        folder = local(entry['folder'],'boardkit-')
        data = load(folder/'design.json')
        require(not step['args'] and not agent.failure and not agent.finished and agent.data==data and
                entry['design']==digest(data) and entry['result']==step['result'],'模型决策与工程输入不一致')
        check_request(log['request'],data)
        agent.attempts.append(entry)
        if i==len(steps):
            break
        report = load(folder/'run.json')
        failure = entry['result']
        require(report['passed'] is False and failure['status']=='failed','未找到失败记录')
        if failure['issue']=='routing':
            try:
                Router(data,load(folder/'placeboard.json')['all']).route()
            except RouteError as exc:
                require(exc.net==failure['net'] and digest(exc.ends)==digest(failure['ends']) and
                        report['error']==str(exc),'故障网络或位置不符')
            else:
                raise ValueError('无法复现布线故障')
            entry.pop('promotions',None)
        elif failure['issue']=='spacing':
            failed_layout(folder,data,entry)
            require(report['current']=='placeboard' and not (folder/'routing.json').exists(),'间距拦截阶段不符')
            entry.pop('moves',None)
        else:
            require(failure['issue']=='ground' and entry['links']==disconnected(folder,data['ground']), '地网故障不符')
        agent.failure = failure
    require(agent.attempts==attempts and agent.plan==log['plan'] and load(root/'design.json')==data,'试算记录已变更')
    verified,_,_,run = checked_run(folder)
    review = local(entry['review'],data['name']+'-review-')
    require(verified==data and snapshot(review/data['name'])==run['files'] and
            sha256((review/run['archive']).read_bytes()).hexdigest()==run['archiveSha256']==entry['archiveSha256'],
            '评审工程或归档已变化')
    checks = run['checks']
    result = verified_result(checks)
    require(entry['result']==result and all(log[k]==v for k,v in result.items()),'验收结果不符')
    return dict(model=MODEL,tools=log['tools'],attempts=len(attempts),archive=run['archiveSha256'],
                source=log['sourceSha256'],pads=checks['pads'],tracks=checks['tracks'],vias=checks['vias'],**result)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name',help='native-replay 下的 wish-... 目录名')
    try:
        print(json.dumps(recheck(parser.parse_args().name),indent=2,ensure_ascii=False))
    except (ValueError,KeyError,OSError,TypeError) as exc:
        parser.exit(1,str(exc)+'\n')
