'''Offline handoff review; embed only images taken from the checked archive.'''
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from shapely.geometry import Point
from shapely.ops import nearest_points

from .delivery import copper, group_lines
from .design import require
from .native import RUNS, save


def bend_probe(before,after,net):
    # Point-to-centreline distance at saved endpoints, not clearance or a signal-quality metric.
    grouped = [group_lines(rows) for rows in (before,after)]
    probe = None
    for i,lines in enumerate((before,after)):
        for name,layer,x,y,u,v,width in lines:
            target = grouped[1-i].get((name,layer,width))
            if name!=net or target is None:
                continue
            for a,b in ((x,y),(u,v)):
                point = Point(round(a*10000),round(b*10000))
                distance = round(point.distance(target)/10000,5)
                if probe is None or distance>probe['mm']:
                    near = nearest_points(point,target)[1]
                    probe = dict(mm=distance,point=[a,b],near=[near.x/10000,near.y/10000],layer=layer)
    return probe


def render(base,current,candidates,response):
    root = Path(__file__).parent
    folder = Path(mkdtemp(prefix='handoff-',dir=RUNS))
    def snapshot(rev,export=False):
        payload = (rev.folder/(rev.design['name']+'-review.zip')).read_bytes()
        require(sha256(payload).hexdigest()==rev.sha,'评审包在渲染前已变化')
        with ZipFile(BytesIO(payload)) as archive:
            image = b64encode(archive.read('review/assembly.png')).decode('ascii')
        if export:
            (folder/(rev.folder.name+'.zip')).write_bytes(payload)
        rows,vias = copper(rev.board)
        return dict(run=rev.folder.name,sha=rev.sha,lines=rows,vias=vias,image=image,
                    size=rev.design['size'],j1=rev.design['parts']['J1'][2:4],
                    checks={k:rev.report['checks'][k] for k in ('erc','strictDrc','groups','tracks','pads','vias','nets')})
    data = dict(base=snapshot(base),current=snapshot(current),plan=response['plan'],choices=[])
    for item,rev in zip(response['candidates'],candidates,strict=True):
        board = snapshot(rev,item['status']=='verified')
        probes = {net:bend_probe(data['current']['lines'],board['lines'],net) for net in response['plan']['protected']}
        data['choices'].append(dict(item,board=board,probes=probes))
    save(folder/'evidence.json',dict(response,probes=[c['probes'] for c in data['choices']]))
    template = (root/'handoff.html').read_text(encoding='utf8')
    icons = (root/'icons.svg').read_text(encoding='utf8')
    page = folder/'index.html'
    page.write_text(template.replace('<!--ICONS-->',icons).replace('<!--DATA-->',
                    json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')),encoding='utf8')
    return page
