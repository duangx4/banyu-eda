"""Run the two isolated text-only B05 probes. No tool execution or retries."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUNS = ROOT / 'native-replay/banyu-bench/B05'
HOST = 'platform.lantian.pro'
MODEL = 'gpt-6.3-astra'


def requests():
    def text(name):
        return (HERE / name).read_text(encoding='utf-8').strip()

    q = text('prompt.txt')
    r = '\n\n'.join([q, text('brief.txt'), text('task.txt')])
    return {stage: dict(model=MODEL, input=prompt, store=False, max_output_tokens=limit)
            for stage, prompt, limit in [('Q', q, 2400), ('R', r, 6000)]}


def save(path, obj):
    data = json.dumps(obj, ensure_ascii=False, indent=2).encode('utf-8')
    with path.open('xb') as out:
        out.write(data)
    return sha256(data).hexdigest()


def call(folder, stage, payload, key):
    report = {'request_sha256': save(folder / f'{stage}.request.json', payload),
              'started': datetime.now(timezone.utc).isoformat(), 'result': 'unavailable'}
    start = time.monotonic()
    conn = HTTPSConnection(HOST, timeout=240)
    try:
        conn.request('POST', '/v1/responses', json.dumps(payload).encode(),
                     {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        response = conn.getresponse()
        report['http'] = response.status
        if response.status != 200:
            return False
        data = json.loads(response.read())
        report.update(model=data.get('model'), status=data.get('status'), usage=data.get('usage'))
        if report['model'] != MODEL:
            return False
        answer = ''.join(c['text'] for item in data.get('output', []) if item['type'] == 'message'
                         for c in item['content'] if c['type'] == 'output_text')
        report['answer_sha256'] = save(folder / f'{stage}.answer.json', answer)
        if report['status'] != 'completed' or not answer.strip():
            report['result'] = 'incomplete'
            return False
        count = (report['usage'] or {}).get('output_tokens')
        if type(count) is not int or not 0 < count <= payload['max_output_tokens']:
            report['result'] = 'budget_unverified' if type(count) is not int or count <= 0 else 'over_budget'
            return False
        report['result'] = 'received'
        return True
    except Exception as exc:
        report['error'] = type(exc).__name__
        return False
    finally:
        conn.close()
        report['elapsed_s'] = round(time.monotonic() - start, 3)
        save(folder / f'{stage}.call.json', report)
        print(stage, report['result'], report.get('http'), report['elapsed_s'], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', help='send Q and R using the configured gateway')
    args = parser.parse_args()
    probes = requests()
    if not args.live:
        print(json.dumps(probes, ensure_ascii=False, indent=2))
        return
    sys.path.insert(0, str(ROOT / 'practice/555-breathing/tools'))
    import api_keys
    key = api_keys.read_key(f'https://{HOST}/v1')
    if not key:
        raise SystemExit('No credential for the configured gateway')
    version = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    folder = RUNS / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    print(folder, flush=True)
    save(folder / 'run.json', dict(commit=version, model=MODEL, gateway=HOST, python=sys.version,
                                   runner_sha256=sha256(Path(__file__).read_bytes()).hexdigest()))
    for stage, payload in probes.items():
        if not call(folder, stage, payload, key):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
