"""Inspect the native 4.1.128 OBJ and top-side Gerber outputs, not a fabrication viewer."""
from pathlib import Path
import math
import re
import sys
from zipfile import ZipFile

from PIL import Image,ImageDraw
from shapely.ops import unary_union

from cli import ROOT,save
sys.path.insert(0,str(ROOT/'experiments/astra-pcb'))
from inspect_artwork import layer


def linearize(data):
    result=[]
    for line in data.splitlines():
        if m:=re.fullmatch(r'G0([23])X(-?\d+)Y(-?\d+)I(-?\d+)J(-?\d+)D01\*',line):
            sense,x,y,i,j=map(int,m.groups())
            cx,cy=prev[0]+i,prev[1]+j
            r=math.hypot(i,j)
            a=math.atan2(-j,-i)
            sign=1 if sense==3 else -1
            angle=sign*((sign*(math.atan2(y-cy,x-cx)-a))%math.tau or math.tau)
            for k in range(1,33):
                t=a+angle*k/32
                result.append(f'G01X{round(cx+r*math.cos(t))}Y{round(cy+r*math.sin(t))}D01*')
            prev=x,y
        else:
            result.append(line)
            if m:=re.match(r'G01X(-?\d+)Y(-?\d+)',line):prev=tuple(map(int,m.groups()))
    return '\n'.join(result)


def draw(out):
    with Image.open(out/'sheet.png') as im:
        im.thumbnail((1640,1150))
        im.save(out/'schematic-preview.png')
    with ZipFile(out/'Gerber.zip') as z:
        groups=[layer(linearize(z.read('Gerber_'+k).decode())) for k in
            ('TopSolderMaskLayer.GTS','TopAssemblyLayer.GTA','TopSilkscreenLayer.GTO')]
    check={'silkMaskGapMm':round(unary_union(groups[0]).distance(unary_union(groups[2])),5)}
    image=Image.new('RGB',(4200,3000),'#152934')
    pen=ImageDraw.Draw(image)
    for group,color in zip(groups,('#984f35','#a1caff','#ffde81')):
        for obj in group:
            pen.polygon([((x+1)*100,(y+1)*100) for x,y in obj.exterior.coords],color)
    image.resize((1260,900),Image.Resampling.LANCZOS).save(out/'layers.png')
    with ZipFile(out/'assembly.obj.zip') as z:
        materials={}
        for line in z.read('Banyu555.mtl').decode().splitlines():
            if line.startswith('newmtl '): key=line.split()[1]
            if line.startswith('Kd '): materials[key]=tuple(round(235*float(v))+15 for v in line.split()[1:])
        vertices=[None]
        faces=[]
        for line in z.read('Banyu555.obj').decode().splitlines():
            if line.startswith('usemtl '): color=materials[line.split()[1]]
            if line.startswith('v '):vertices.append(tuple(map(float,line.split()[1:])))
            if line.startswith('f '):
                pts=[vertices[int(p.split('/')[0])] for p in line.split()[1:]]
                faces.append((sum(t[2] for t in pts)/len(pts),color,pts))
    top=Image.new('RGB',(4200,3200),'#183f3e')
    canvas=ImageDraw.Draw(top)
    for height,color,pts in sorted(faces,key=lambda f:f[0]):
        if height>0:canvas.polygon([((x+1)*100,(1-y)*100) for x,y,z in pts],color)
    top.resize((1260,960),Image.Resampling.LANCZOS).save(out/'models.png')
    check['vertices']=len(vertices)-1
    check['faces']=len(faces)
    save(out/'preview.json',check)
    print(check)


if __name__=='__main__':draw(Path(sys.argv[1]))
