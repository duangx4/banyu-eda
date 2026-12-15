"""Conservative XY screening of the X1 4.1.128 OBJ export, independent of assembly artwork."""
from itertools import combinations
from zipfile import ZipFile
import numpy as np
import shapely as sh
from x1 import OUT, load, save


def bodies(folder):
    parts=load(folder/'board.json')
    names=['BT1']+[f'C{i}' for i in range(1,38)]+['D1','D2']+[f'J{i}' for i in range(1,10)]+['L1']+[f'R{i}' for i in range(1,36)]+['SW1','SW2','SW3']+[f'U{i}' for i in range(1,10)]+['Y1','Y2']
    counts=[3]*38+[5,5,5,3,5,3,4,3,3,4,4,5]+[5]*35+[6,6,3,4,4,3,3,4,5,4,4,3,3,4]
    assert set(names)==set(parts) and len(names)==len(counts)==99
    with ZipFile(folder/'assembly.obj.zip') as z:
        src=z.read('BanyuX1.obj').decode()
    groups=src.split('usemtl ')[1:]
    assert len(groups)==sum(counts)+1, 'different OBJ material grouping; inspect before use'
    vertices=np.array([[0,0,0]]+[list(map(float,l.split()[1:])) for l in src.splitlines() if l.startswith('v ')])
    vertices[:,1]*=-1
    meshes={};start=0
    for ref,count in zip(names,counts):
        faces=[[int(s.split('/')[0]) for s in l.split()[1:]] for g in groups[start:start+count] for l in g.splitlines() if l.startswith('f ')]
        start+=count
        triangles=vertices[faces]
        meshes[ref]=triangles
    # The final material of the CAN IC and the first of Y1 are coalesced in this exporter.
    mask=meshes['U9'][:,:,0].mean(axis=1)>20
    meshes['Y1']=np.concatenate([meshes['Y1'],meshes['U9'][mask]])
    meshes['U9']=meshes['U9'][~mask]
    result={}
    for ref,tris in meshes.items():
        points=tris[:,:,:2].reshape(-1,2)
        mid=(points.min(0)+points.max(0))/2
        pos=np.array([parts[ref]['x'],-parts[ref]['y']])*.0254
        assert np.linalg.norm(mid-pos)<(3 if ref.startswith(('J','SW','BT')) else .6),(ref,mid,pos)
        # Convex hull is a fast conservative screen. Resolve nearby parts from individual faces.
        result[ref]=sh.convex_hull(sh.multipoints(points))
    return result,meshes


def inspect(folder,shifts=None):
    shapes,meshes=bodies(folder);near=[];projections={};below=[]
    if shifts:
        from shapely.affinity import translate
        for r,(dx,dy) in shifts.items():
            shapes[r]=translate(shapes[r],dx,dy)
            meshes[r][:,:,:2]+=[dx,dy]
    def actual(name):
        if name not in projections:
            triangles=sh.polygons(np.round(meshes[name][:,:,:2],5))
            projections[name]=sh.union_all(triangles[sh.area(triangles)>1e-10],grid_size=.00001)
        return projections[name]
    for a,b in combinations(shapes,2):
        gap=shapes[a].distance(shapes[b])
        if gap>.60:continue
        pa,pb=actual(a),actual(b)
        gap=pa.distance(pb);area=pa.intersection(pb).area
        if gap<.25:below.append([a,b,gap])
        if gap<.60:near.append([a,b,round(gap,4),round(area,5)])
    near.sort(key=lambda x:(x[2],-x[3]))
    report=dict(parts=len(shapes),pairs=len(shapes)*(len(shapes)-1)//2,near=near,
                belowQuarterMm=below,overlaps=[a for a in near if a[3]>0])
    print(len(near),'close pairs:',near[:20],flush=True)
    return report


if __name__=='__main__':
    report=inspect(OUT)
    if OUT.name!='X1-B':save(OUT/'mechanical.json',report)
