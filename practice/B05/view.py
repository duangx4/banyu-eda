from x1 import OUT
from PIL import Image,ImageDraw
from zipfile import ZipFile
from collections import Counter

def model():
    with ZipFile(OUT/'assembly.obj.zip') as z:
        colors={}
        for line in z.read('BanyuX1.mtl').decode().splitlines():
            if line.startswith('newmtl '):key=line.split()[1]
            if line.startswith('Kd '):colors[key]=tuple(round(235*float(v))+15 for v in line.split()[1:])
        vertices=[None];faces=[]
        for line in z.read('BanyuX1.obj').decode().splitlines():
            if line.startswith('usemtl '): color=colors[line.split()[1]]
            if line.startswith('v '):vertices.append(tuple(map(float,line.split()[1:])))
            if line.startswith('f '):
                pts=[vertices[int(p.split('/')[0])] for p in line.split()[1:]]
                faces.append((sum(t[2] for t in pts)/len(pts),color,pts))
    im=Image.new('RGB',(3100,2350),'#11202a');draw=ImageDraw.Draw(im)
    draw.rectangle((50,50,3050,2300),'#155051')
    for x in [4,58]:
        for y in [4,43]:draw.ellipse((x*50-55,y*50-55,x*50+55,y*50+55),'#11202a')
    for h,c,pts in sorted(faces,key=lambda f:f[0]):
        if h>0:draw.polygon([((x+1)*50,(1-y)*50) for x,y,z in pts],c)
    im.resize((1240,940),Image.Resampling.LANCZOS).save(OUT/'models.png')
    print(len(faces))
def print_layers():
    from preview import layer,linearize
    from shapely.ops import unary_union
    with ZipFile(OUT/'Gerber.zip') as z:
        def read(key):return layer(linearize(z.read('Gerber_'+key).decode()))
        for side,mask,silk in [('top','TopSolderMaskLayer.GTS','TopSilkscreenLayer.GTO'),('back','BottomSolderMaskLayer.GBS','BottomSilkscreenLayer.GBO'),('assembly',None,'TopAssemblyLayer.GTA')]:
            groups=[read(mask) if mask else [],read(silk)]
            if mask:
                openings=unary_union(groups[0]);ink=unary_union(groups[1]);print(side,openings.distance(ink),str(openings.intersection(ink).bounds))
            im=Image.new('RGB',(3100,2350),'#123938');draw=ImageDraw.Draw(im)
            for objects,c in zip(groups,['#d99d52','#ecfff6']):
                for geom in objects:draw.polygon([((x+1)*50,(y+1)*50) for x,y in geom.exterior.coords],c)
            if side=='back':im=im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            im.resize((1240,940),Image.Resampling.LANCZOS).save(OUT/(side+'.png'))
if __name__=='__main__':model();print_layers()
