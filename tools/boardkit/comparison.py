'''Render verified before/after assemblies with measured input copper and a shared pin table.'''
import json
from pathlib import Path
from tempfile import mkdtemp

from . import tasks
from .delivery import check_breakouts, copper
from .design import require
from .native import RUNS
from .operations import checked_run


def pair(task):
    result = tasks.result(task)
    state = tasks.current(task,result['revision'])
    require('parent' in state,'请选择已复验的入口换边子任务')
    base = tasks.current(state['parent']['id'],state['parent']['revision'])
    require(base['sha256']==state['parent']['sha256'],'原件已变化')
    versions = []
    pinout = []
    for item in (base,state):
        outcome = item['outcome']
        folder = tasks.local(outcome['folder'],'boardkit-')
        data,board,_,info = checked_run(folder)
        rows = check_breakouts(data,board)
        require(not pinout or pinout==rows,'排针表不一致')
        pinout = rows
        lines = [line for line in copper(board)[0] if line[0]=='V12']
        versions.append(dict(path='../'+outcome['review']+'/',archive=info['archive'],lines=lines,
                             pads=board.describe(board.parts['J1'])['pads'],checks=outcome['checks'],
                             archiveSha256=info['archiveSha256'],size=data['size']))
    return dict(versions=versions,pins=pinout,retained=result['retained'],limits=state['limits'],
                fixture=state['approval']['source']=='fixture',
                displacement=state['proposal']['inlet']['change']['displacementMm'],
                verticalMargin=state['proposal']['interface']['plugMarginMm'],
                channel=base['channel'],risks=result['risks'])


def export(ids):
    require(1<=len(ids)<=4 and len(set(ids))==len(ids),'请选择 1 至 4 个不同的换边任务')
    records = [pair(task) for task in ids]
    template = Path(__file__).with_name('comparison.html').read_text(encoding='utf8')
    icons = Path(__file__).with_name('icons.svg').read_text(encoding='utf8')
    payload = json.dumps(records,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    folder = Path(mkdtemp(prefix='Banyu-diff-',dir=RUNS))
    page = folder/'index.html'
    page.write_text(template.replace('<!--ICONS-->',icons).replace('<!--PAIRS-->',payload),encoding='utf8')
    return dict(status='compared',pairs=len(records),page=page.relative_to(RUNS.parent).as_posix())
