"""Render this board's exported 4.5 mm stroke layers and mask flashes for review."""
import re
import sys
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from task import save


def layer(data):
    if '%FSLAX45Y45*%' not in data or '%MOMM*%' not in data:
        raise ValueError('Unsupported Gerber format')
    tools = {}
    shapes = []
    region = None
    for s in data.splitlines():
        if not s or s.startswith(('G04','G75','%FS','%MO','%AMRoundRect','M02')):
            continue
        if match := re.fullmatch(r'%ADD(\d+)(C|O|RoundRect),([^*]+)\*%',s):
            tools[match[1]] = match[2],list(map(float,match[3].split('X')))
        elif match := re.fullmatch(r'G54D(\d+)\*',s):
            tool,params = tools[match[1]]
        elif s=='G36*':
            region = []
        elif s=='G37*':
            shapes.append(Polygon(region))
            region = None
        elif match := re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0([123])\*',s):
            x,y = int(match[1])/1e5,-int(match[2])/1e5
            radius = params[0]/2
            if region is not None:
                region.append((x,y))
            elif match[3]=='1':
                shapes.append(LineString([last,(x,y)]).buffer(radius))
            elif match[3]=='3':
                if tool=='C':
                    shapes.append(Point(x,y).buffer(radius))
                elif tool=='O':
                    a,b = params
                    r = min(a,b)/2
                    shapes.append(LineString([(x-a/2+r,y-b/2+r),(x+a/2-r,y+b/2-r)]).buffer(r))
                else:
                    _,a,b,c,d = params
                    w,h = max(abs(a),abs(c)),max(abs(b),abs(d))
                    shapes.append(box(x-w,y-h,x+w,y+h).buffer(radius))
            last = (x,y)
        else:
            raise ValueError(s)
    return shapes


def preview(folder):
    with ZipFile(folder/'Gerber.zip') as z:
        mask,silk,assembly = [layer(z.read('Gerber_'+name).decode()) for name in
            ('TopSolderMaskLayer.GTS','TopSilkscreenLayer.GTO','TopAssemblyLayer.GTA')]
        for name in ('TopLayer.GTL','BottomLayer.GBL'):
            if b'G36*' not in z.read('Gerber_'+name):
                raise ValueError(f'No copper region: {name}')
    check = {'maskToSilkMm':round(unary_union(mask).distance(unary_union(silk)),5),
             'assemblyToSilkMm':round(unary_union(assembly).distance(unary_union(silk)),5)}
    print(check)
    save(folder/'artwork.json',check)
    for name,groups in [('layers',[(mask,'#704334'),(assembly,'#93b2ff'),(silk,'#ffdb6c')]),
                        ('silk',[(mask,'#bb9656'),(silk,'#fbfaf0')]),('assembly',[(assembly,'#b3c8ff')])]:
        image = Image.new('RGB',(4200,3000),'#101c26')
        draw = ImageDraw.Draw(image)
        for shapes,color in groups:
            for obj in shapes:
                draw.polygon([((x-99)*100,(y-79)*100) for x,y in obj.exterior.coords],color)
        image.resize((1470,1050),Image.Resampling.LANCZOS).save(folder/(name+'.png'))
    with Image.open(folder/'schematic.png') as image:
        image.crop((1315,440,1860,855)).save(folder/'U1.png')


if __name__ == '__main__':
    preview(Path(sys.argv[1]))
