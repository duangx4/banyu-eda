"""One explicit, credential-manager-backed call. Never send a PCB or a reference solution."""
import argparse
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from task import EVIDENCE, PRACTICE, read, save

sys.path.insert(0, str(PRACTICE / 'tools'))
import api_keys

PROMPT = '''为这块双层555呼吸灯设计顶面布局。只返回 JSON 对象，键为各可移动位号，值为 [x,y,角度]，每个一次，不输出固定件或解释。不使用任何工具。
单位mm，右下为正。fixed为锁定接口，不可移动。角度仅0/90/180/270，90度将(dx,dy)变成(dy,-dx)。courtyard是零度相对于原点的[left,top,right,bottom]；pads为[脚号,网络,dx,dy,宽,高]。所有可动件旋转后的矩形包络须完全在倒角板内，不与任何其它包络重叠，建议留0.35mm或更宽的间隔。锁件允许伸出板外。预留丝印和布线通道。板边已有标记，请尽量避开 y<84、y>99.5。采用0.27mm线宽/0.22mm间距，过孔0.70/0.35mm。兼顾可布通、少过孔、短线和回流；特别照顾U1输入输出电容、U2和U3的旁路C5和C7、定时及反馈。自行检查坐标后直接输出。'''


def ask(args):
    task = read(EVIDENCE / 'task.json')
    prompt = PROMPT + '\n' + json.dumps(task, separators=(',', ':'))
    if args.feedback:
        prompt += '\n修正上次方案，仍输出全部可动件：' + json.dumps(read(args.feedback), ensure_ascii=False)
    base = api_keys.normalize_api_url(args.gateway)
    if base not in {'https://platform.lantian.pro/v1', 'https://botcf.com/v1'}:
        raise ValueError('Unexpected endpoint')
    key = api_keys.read_key(base)
    if not key:
        raise ValueError('Use the project api_keys.py set command for this endpoint first')
    target = args.directory
    target.mkdir(parents=True, exist_ok=False)
    payload = dict(model=args.model, input=prompt, reasoning={'effort': 'high'}, store=False)
    save(target / 'request.json', payload)
    report = dict(requested=args.model, gateway=base, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    start = time.monotonic()
    conn = HTTPSConnection(urlsplit(base).hostname, timeout=240)
    try:
        conn.request('POST', '/v1/responses', json.dumps(payload).encode(),
                     {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        response = conn.getresponse()
        report['http'] = response.status
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}')
        data = json.loads(response.read())
        report.update(returned=data.get('model'), status=data.get('status'), usage=data.get('usage'))
        if report['returned'] != args.model or report['status'] != 'completed':
            raise ValueError('Model or status mismatch')
        text = ''.join(c['text'] for item in data['output'] if item['type'] == 'message'
                       for c in item['content'] if c['type'] == 'output_text')
        save(target / 'answer.json', text)
    finally:
        conn.close()
        report['elapsed_s'] = round(time.monotonic() - start, 3)
        save(target / 'call.json', report)
        print(report)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('model', choices=('gpt-6.3-astra', 'gpt-6.2-astra'))
    p.add_argument('directory', type=Path)
    p.add_argument('--gateway', default='https://platform.lantian.pro/v1')
    p.add_argument('--feedback', type=Path)
    ask(p.parse_args())
