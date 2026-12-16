'''Use only the public pilot inputs in a fresh task. No existing task or approval can be supplied.'''
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from tools.boardkit import tasks
from tools.boardkit.design import require

REQUEST = '做块 STM32 主控板，接现有电源，能看供电状态。'
ELECTRICAL = dict(mcu='STM32F103C8T6',vin=12,supplyMa=350,outputs='5+3.3-led',mcuMa=95,
                  load5Ma=110,load33Ma=35,buckMw=400,ldoMw=300,headers='all48-vbat33')
MECHANICAL = dict(harness='PHR-2-top',pin1='positive',side='left',widthMm=88,heightMm=60,plugMm=19,freeMm=24)


def exercise(channel,bun=None,build=False):
    def send(action,**payload):
        cmd = [sys.executable,'-I','-B','-X','utf8',str(ROOT/'experiments/omp-base/banyu.py'),'task']
        message = None
        if channel=='agent':
            cmd.append('agent')
            message = json.dumps(dict(action=action,**payload))
        else:
            cmd.extend([action,payload['request'] if action=='submit' else payload['id']])
            if action in ('answer','plan'):
                cmd.append(str(payload['revision']))
            if action=='answer':
                cmd.extend(f'{k}={v}' for k,v in payload['answers'].items())
                cmd.extend(['--source',payload['source']])
        if action=='plan':
            cmd.extend(['--model','deepseek'])
        response = subprocess.run(cmd,input=message,stdout=subprocess.PIPE,encoding='utf8',cwd=ROOT)
        value = json.loads(response.stdout)
        require(response.returncode==0,value.get('error','任务执行失败'))
        return value
    state = send('submit',request=REQUEST)
    task = state['id']
    print('task',task,channel,flush=True)
    for source,answers in [('电控试题 v1',ELECTRICAL),('机械试题 v1',MECHANICAL)]:
        require(state['status']=='clarify' and send('status',id=task)==state,'试题缺参未拦截')
        state = send('answer',id=task,revision=state['revision'],source=source,answers=answers)
    require(state['status']=='ready' and state['revision']==3,'资料未齐')
    if not bun:
        return dict(id=task,status='ready',revision=3)
    state = send('plan',id=task,revision=3)
    require(state['status']=='awaiting_confirmation' and state['id']==task and state['request']==REQUEST
            and state['answers']=={**ELECTRICAL,**MECHANICAL} and state['revision']==5,'仅接受本次固定试题')
    if not build:
        return dict(id=task,status=state['status'],planning=state['planning'])
    code = state['proposal']['code']
    result = tasks.build(task,5,code,bun,source='fixture')
    require(result['status']=='verified',result.get('error','未交付'))
    try:
        tasks.build(task,5,code,bun,source='fixture')
    except ValueError:
        return send('result',id=task)
    raise RuntimeError('重复确认未拦截')


if __name__=='__main__':
    import banyu
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('channel',choices=['terminal','agent'])
    parser.add_argument('--model',choices=['deepseek'],help='调用 DeepSeek Flash，可能计费')
    parser.add_argument('--build',action='store_true',help='只对本次合成试题做测试确认，试建独立工程')
    args = parser.parse_args()
    if args.build and not args.model:
        parser.error('--build 需要 --model deepseek')
    print(json.dumps(exercise(args.channel,banyu.bun_runtime() if args.model else None,args.build),ensure_ascii=False,indent=2))
