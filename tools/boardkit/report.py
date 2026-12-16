'''Export an offline review alongside a working copy of a verified project.'''
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from .delivery import bill, check_breakouts, copper, snapshot
from .design import require
from .native import RUNS, load
from .operations import checked_run


def render_report(folder):
    data, board, _, info = checked_run(folder)
    name = data['name']
    archive = name+'-review.zip'
    payload = (folder/archive).read_bytes()
    require(sha256(payload).hexdigest()==info['archiveSha256'], '评审包已经改变')
    out = Path(mkdtemp(dir=RUNS,prefix=name+'-review-'))
    (out/archive).write_bytes(payload)
    with ZipFile(BytesIO(payload)) as z:
        for key in info['files']:
            path = out/name/key
            require(path.resolve().is_relative_to((out/name).resolve()),'工程文件路径越界')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(z.read(name+'/'+key))
        for key in ('assembly.png','silk.png','sheet.png','BOM.csv','Gerber.zip','checks.json','integrity.json'):
            (out/key).write_bytes(z.read('review/'+key))
        if data.get('breakouts'):
            (out/'pinout.csv').write_bytes(z.read('review/pinout.csv'))
    require(snapshot(out/name) == info['files'],'评审副本不一致')
    lines,vias = copper(board)
    summary = dict(name=name, size=data['size'], archive=archive, checks=info['checks'],
                   analysis=info['analysis'], retained=info.get('retained'), parts=board.inventory()['parts'],
                   bom=bill(out/'BOM.csv'), nets=load(out/'integrity.json')['nets'],lines=lines,vias=vias,
                   pinout=check_breakouts(data,board))
    template = Path(__file__).with_name('review.html').read_text(encoding='utf-8')
    icons = Path(__file__).with_name('icons.svg').read_text(encoding='utf-8')
    model = json.dumps(summary,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    page = out/'index.html'
    page.write_text(template.replace('<!--ICONS-->',icons).replace('<!--DATA-->',model),encoding='utf-8')
    return page
