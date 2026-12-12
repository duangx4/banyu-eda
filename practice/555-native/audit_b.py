"""Review the native 555 Rev B export. Only supports the checked 4.1.128 OBJ grouping."""
from itertools import combinations
from pathlib import Path
from zipfile import ZipFile
import math
import sys

import numpy as np
import shapely as sh

from cli import load, save
from verify import active, require


def mechanical(folder, parts):
    counts = {**dict.fromkeys([f'C{i}' for i in range(1,8)],3),
              'D1':5, 'J1':4, 'J2':3, **dict.fromkeys([f'R{i}' for i in range(1,8)],5),
              'SW1':3, 'U1':4, 'U2':3, 'U3':4}
    require(set(parts)==set(counts), 'unexpected assembly')
    with ZipFile(folder/'assembly.obj.zip') as z:
        obj=z.read('Banyu555.obj').decode()
    groups=obj.split('usemtl ')[1:]
    require(len(groups)==sum(counts.values())+1, 'OBJ grouping changed')
    verts=np.array([[0,0,0]]+[list(map(float,l.split()[1:])) for l in obj.splitlines() if l.startswith('v ')])
    verts[:,1]*=-1
    hulls,meshes={},{}
    start=0
    for ref,count in counts.items():
        faces=[[int(s.split('/')[0]) for s in l.split()[1:]] for group in groups[start:start+count]
               for l in group.splitlines() if l.startswith('f ')]
        start+=count
        xy=verts[faces,:2]
        points=xy.reshape(-1,2)
        center=(points.max(0)+points.min(0))/2
        pos=np.array([parts[ref]['x'],-parts[ref]['y']])*.0254
        require(np.linalg.norm(pos-center)<(3 if ref in ('SW1','J1','J2') else .25), 'OBJ position '+ref)
        hulls[ref]=sh.convex_hull(sh.multipoints(points))
        meshes[ref]=xy
    # Hull distance is a lower bound. Resolve candidates with the actual face projections.
    projections={}
    def body(ref):
        if ref not in projections:
            triangles=sh.polygons(meshes[ref])
            projections[ref]=sh.union_all(triangles[sh.area(triangles)>1e-10],grid_size=.00001)
        return projections[ref]
    pairs=sorted((hulls[a].distance(hulls[b]),a,b) for a,b in combinations(hulls,2))
    best=float('inf')
    close=[]
    for bound,a,b in pairs:
        if bound>max(best,1):break
        gap=body(a).distance(body(b))
        best=min(best,gap)
        close.append([a,b,round(gap,4),round(body(a).intersection(body(b)).area,6)])
    close.sort(key=lambda row:row[2])
    return dict(pairs=len(pairs),minGapMm=round(best,4),nearest=close,overlaps=[r for r in close if r[3]>0])


def inspect_board(out):
    parts=load(out/'final.json')['all']
    report=mechanical(out,parts)
    items=active(out/'Banyu555/pcb/PCB1.epcb2','PCB')
    def pad(ref,number):
        return next(p[2:4] for p in parts[ref]['pads'] if p[0]==number)
    report['padDistanceMm']={a+'.'+i+' to '+b+'.'+j:round(math.dist(pad(a,i),pad(b,j))*.0254,3)
        for a,i,b,j in [('U1','4','C1','1'),('U1','3','C2','1'),('U2','8','C5','1'),('U3','5','C7','1')]}
    report['bottomTracks']=sum(k in ('LINE','POLY','ARC') and d.get('layerId')==2 for k,d in items)
    report['nonGroundVias']=sum(k=='VIA' and d['netName']!='GND' for k,d in items)
    return report


if __name__=='__main__':
    folder=Path(sys.argv[1])
    report=inspect_board(folder)
    print(report)
    save(folder/'mechanical.json',report)
    require(report['minGapMm']>=.3 and not report['overlaps'],'model clearance')
    require(not report['bottomTracks'] and not report['nonGroundVias'],'unexpected layer transition')
