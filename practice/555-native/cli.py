import json
import runpy
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = runpy.run_path(str(ROOT/'tools/verify-cli.py'))
cli = TOOLS['cli']


def read(p):
    return p.read_text('utf-8-sig')


def load(p):
    return json.loads(read(p))


def save(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')


def action(out,phase,arguments):
    project = out/'Banyu555/Banyu555.eprj3'
    if phase=='init':
        project.parent.mkdir(parents=True,exist_ok=False)
        save(project,dict(name='Banyu555',format='folder',ticket=1,g_ticket=1,boards=[],
            config={'defaultSheet':'','settings':{}},profile={key:{} for key in
                ('boards','schematics','sheets','pcbs','panels','blockSymbols','simSchematics','simulations')}))
    report = {'sessions':[]}
    try:
        with TOOLS['session'](project,report) as sid:
            ready = '''const p=await eda.dmt_Project.getCurrentProjectInfo();
            return p && await eda.dmt_Project.waitForReady(p.uuid,2000) ? p.uuid : null;'''
            deadline = time.monotonic()+25
            while not (pid:=cli('invoke','--session',sid,'--code',ready)):
                if time.monotonic()>deadline:
                    raise TimeoutError('project not ready')
                time.sleep(.25)
            args = dict(arguments,phase=phase,pid=pid)
            script = out/(phase+'.js')
            script.write_text('const input='+json.dumps(args,ensure_ascii=False)+';\n'+read(HERE/'editor.js'),encoding='utf8')
            result = cli('invoke','--session',sid,'--code-file',script,'--timeout','115000')
            for key,data in result.pop('files',{}).items() if isinstance(result,dict) else []:
                if Path(key).name!=key: raise ValueError(key)
                TOOLS['export_file'](data,out/key)
            save(out/(phase+'.json'),result)
            return result
    finally:
        save(out/(phase+'-session.json'),report)
