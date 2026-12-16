'''板语 STM32 任务。委托接口仅接单、续答、规划和查询，工程试建由本机确认。'''
import argparse
from contextlib import redirect_stdout
import json
import subprocess
import sys
from zipfile import BadZipFile

from . import tasks
from .design import require


def pairs(items):
    values = {}
    for key,value in items:
        require(key not in values,'字段重复 '+key)
        values[key] = value
    return values


def dispatch(message,bun=None,channel='agent'):
    fields = {'submit':{'request'},'answer':{'id','revision','answers','source'},'status':{'id'},
              'plan':{'id','revision'},'result':{'id'},'revise':{'id','revision','limits','source'}}
    require(isinstance(message,dict),'需要 JSON 对象')
    action = message.get('action')
    require(isinstance(action,str) and action in fields and message.keys()==fields[action]|{'action'},
            '操作或字段不受支持，委托接口不能确认或建板')
    if 'revision' in message:
        require(type(message['revision']) is int and message['revision']>0,'需要有效任务版本')
    if action=='submit':
        return tasks.submit(message['request'],channel)
    task = message['id']
    if action=='answer':
        return tasks.answer(task,message['revision'],message['answers'],message['source'])
    if action=='revise':
        return tasks.revise(task,message['revision'],message['limits'],message['source'],channel)
    if action=='plan':
        require(bun,'规划需本机明确指定 --model deepseek')
        return tasks.plan(task,message['revision'],bun)
    if action=='status':
        return tasks.current(task)
    return tasks.result(task)


def review_summary(state,proposal):
    table,facts = proposal['interface'],proposal['answers']
    rails = table['power']['rails']
    width,height = table['sizeMm']
    print(f"{state['id']} 第 {state['revision']} 版  |  {facts['mcu']}  |  {width} × {height} mm")
    print('本次用途',json.dumps(state['request'],ensure_ascii=False))
    print(table['view'])
    for ref in ('J1','J2'):
        port = table['connectors'][ref]
        pins = '  '.join(f'{pin} 脚 {net}' for pin,net in port['pins'].items())
        print(f"{ref} {port['part']}  {port['xyMm']}  {port['angle']}°  {pins}")
    print(f"{table['harness']} 顶插，需 {facts['plugMm']} mm，净空 {facts['freeMm']} mm，余量 {table['plugMarginMm']} mm。")
    print(f"12 V 输入估算 {rails['V12']['loadMa']} mA，电源能力 {facts['supplyMa']} mA。引出 {len(table['pinout'])} 脚。")
    for net,name,limit in [('V5','5 V','buckMw'),('V33','3.3 V','ldoMw')]:
        print(f"{name} 估算负载 {rails[net]['loadMa']} mA，稳压损耗 {rails[net]['lossMw']} mW，预算 {facts[limit]} mW。")
    if 'inlet' in proposal:
        info = proposal['inlet']
        limits,change = proposal['limits'],info['change']
        print(f"原版 {proposal['parent']['id']}  J1 {change['old']} → {change['target']} mm。")
        print(f"位移 {change['displacementMm']} mm，上限 {limits['reachMm']} mm，插头包络 {limits['plugWidthMm']} × {limits['plugDepthMm']} mm。")
        print(f"12 V 总线长 {info['before']['lengthMm']} → {info['after']['lengthMm']} mm，插拔包络净距 {change['sweep']['gapMm']} mm。")
        print('仅改副本，移动 J1 并重布输入支路。其余器件和排针保持原样。')
    else:
        print('允许 DeepSeek 在本机试建至多四份独立副本，仅可修复布线。')
    for risk in table['risks']:
        print('待核',risk)


def review(task,bun):
    state = tasks.current(task)
    require(state['status']=='awaiting_confirmation','当前没有待确认的方案')
    require(sys.stdin.isatty() and sys.stdout.isatty(),'确认仅限本机交互终端')
    require('parent' in state or bun,'试建新板需指定 --model deepseek')
    proposal = tasks.approved_plan(state,state['proposal']['code'])
    print(json.dumps(proposal,ensure_ascii=False,indent=2))
    review_summary(state,proposal)
    prompt = '输入“确认”执行，其他输入取消本次操作。\n'
    if input(prompt).strip()!='确认':
        return dict(id=task,status='cancelled')
    with redirect_stdout(sys.stderr):
        return tasks.build(task,state['revision'],proposal['code'],bun,source='local-cli')


def parse_fields(items):
    answers = []
    for item in items:
        key,sep,value = item.partition('=')
        require(sep and value,'请按 字段=值 填写')
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = value
        answers.append((key,parsed))
    return pairs(answers)


def main(argv,bun):
    parser = argparse.ArgumentParser(prog='banyu.ps1 task',description=__doc__)
    commands = parser.add_subparsers(dest='action',required=True)
    commands.add_parser('submit',help='提交设计用途').add_argument('request')
    commands.add_parser('compare',help='生成换边前后离线对照页').add_argument('ids',nargs='+')
    for action,help_text in [('answer','按版本补充答复'),('status','查询问题、进度和接口表'),
                             ('plan','调用 OMP 生成方案'),('review','本机确认并试建独立工程'),
                             ('revise','预览电源入口换边，保留线束、板框和排针'),
                             ('result','复核并查询交付物'),('agent','从标准输入读取一个 JSON 委托')]:
        cmd = commands.add_parser(action,help=help_text)
        if action!='agent':
            cmd.add_argument('id')
        if action in ('answer','plan','revise'):
            cmd.add_argument('revision',type=int)
        if action in ('plan','agent','review'):
            cmd.add_argument('--model',choices=['deepseek'],required=action=='plan',help='按答复发送设计参数，可能计费')
        if action in ('answer','revise'):
            cmd.add_argument('fields',nargs='+',metavar='字段=值')
            cmd.add_argument('--source',required=True,help='答复来源或资料版本，保存在本机')
    args = vars(parser.parse_args(argv))
    action = args['action']
    runtime = bun if args.pop('model',None) else None
    try:
        if action=='compare':
            from .comparison import export
            result = export(args['ids'])
        elif action=='review':
            result = review(args['id'],runtime)
        else:
            if action=='agent':
                raw = sys.stdin.buffer.read(16385)
                require(len(raw)<=16384,'委托超过 16 KiB')
                args = json.loads(raw.decode('utf-8-sig'),object_pairs_hook=pairs)
            elif action in ('answer','revise'):
                args['answers' if action=='answer' else 'limits'] = parse_fields(args.pop('fields'))
            with redirect_stdout(sys.stderr):
                result = dispatch(args,runtime,'agent' if action=='agent' else 'terminal')
        print(json.dumps(result,allow_nan=False,ensure_ascii=False,indent=None if action=='agent' else 2))
        return 0
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,subprocess.SubprocessError,BadZipFile) as error:
        print(json.dumps(dict(status='error',error=str(error)[:300]),ensure_ascii=False))
        return 1
