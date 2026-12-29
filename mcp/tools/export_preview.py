"""Standalone official CLI export. Never imported by the MCP server."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.banyu.workspace.project import observation_inventory, stable_read, snapshot
from src.banyu.core.values import require
from src.banyu.knowledge.exports import artwork


def invoke_cli(executable, *args):
    process = subprocess.run([executable, *args], capture_output=True, timeout=100)
    reply = json.loads(process.stdout.decode('utf-8-sig'))
    if process.returncode or not reply.get('ok'):
        raise RuntimeError(str(reply.get('error', {}).get('code', 'CLI error')))
    return reply.get('value')


def export(project, target):
    require(target.suffix == '.json' and not target.exists(), '请选用新的 .json 输出路径')
    require(target.parent.resolve(strict=True).is_dir(), '输出目录不存在')
    cli = shutil.which('lceda-pro.exe')
    require(cli, '找不到官方 lceda-pro.exe')
    plan, _ = observation_inventory(project)
    files = plan['files']
    with tempfile.TemporaryDirectory(prefix='banyu-view-', ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        for name, expected in files.items():
            payload = stable_read(project.parent / name)
            require(sha256(payload).hexdigest() == expected, '复制时工程变动')
            (root/name).parent.mkdir(parents=True, exist_ok=True)
            (root/name).write_bytes(payload)
        clone = root / project.name
        opened = invoke_cli(cli, 'open', '--headless', 'true', '--path', str(clone))
        require(opened['headless'] and Path(opened['path']).resolve() == clone.resolve(),
                'CLI 未返回本次临时工程')
        sid = str(opened['sessionId'])

        def run(code):
            return invoke_cli(cli, 'invoke', '--session', sid, '--code', code)

        try:
            until = time.monotonic() + 30
            while not run('return !!(await eda.dmt_Project.getCurrentProjectInfo())'):
                require(time.monotonic() < until, '工程加载超时')
                time.sleep(0.5)
            uuid = json.dumps(plan['pcbId'])
            result = run('const e=eda.dmt_EditorControl,t=await e.openDocument(' + uuid + ');'
                         'return {tab:t,ready:await e.waitForDocumentReady(t)}')
            require(result['ready'] and result['tab'].split('@')[0] == plan['pcbId'], 'PCB 未就绪')
            data = run("""
                const f=await eda.pcb_ManufactureData.getGerberFile('BanyuPreview');
                if (!f || !f.size || f.size>8388608) throw Error('Gerber size');
                const bytes=new Uint8Array(await f.arrayBuffer());
                let s='';
                for(let i=0;i<bytes.length;i+=8192)
                  s+=String.fromCharCode(...bytes.subarray(i,i+8192));
                return btoa(s);
            """)
        finally:
            invoke_cli(cli, 'session', 'close', '--session', sid, '--destroy', 'true')
        require(sha256(stable_read(root / plan['pcb'])).hexdigest() == files[plan['pcb']],
                '原生打开后临时 PCB 字节变化，拒绝关联')
    raw = base64.b64decode(data, validate=True)
    layers = artwork(raw)
    require('GKO' in layers and ('GTO' in layers or 'GBO' in layers), '缺少板框或丝印')
    require(snapshot(project.parent) == files, '导出期间工程已变动，请重新绑定')
    info = dict(format='banyu-gerber-v1', pcbSha256=files[plan['pcb']],
                gerberSha256=sha256(raw).hexdigest())
    with target.open('x', encoding='utf8') as stream:
        json.dump(dict(info, gerber=data), stream)
    print(json.dumps(info))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    export(args.project.absolute(), args.output.absolute())
