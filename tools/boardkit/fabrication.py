'''Read EasyEDA Pro metric plots and compare the effective Gerber commands.'''
from collections import Counter
from hashlib import sha256
import math
import re
import runpy
import sys
from zipfile import ZipFile

from PIL import Image, ImageDraw
from shapely.geometry import Point
from shapely.ops import unary_union

from .design import require
from .native import ROOT

PASTE = runpy.run_path(str(ROOT/'practice/B05/paste_via.py'))
ANGLES = runpy.run_path(str(ROOT/'practice/B05/trace_angles.py'))


def plot_commands(raw):
    # Same normalisation as B05/reopen_eco. Aperture numbers may differ on re-export.
    apertures = {}
    for line in raw.splitlines():
        if definition := re.fullmatch(rb'%ADD(\d+)([A-Za-z][^*]*)\*%',line):
            require(definition[1] not in apertures,'重复光圈')
            apertures[definition[1]] = definition[2]
        elif selection := re.fullmatch(rb'G54D(\d+)\*',line):
            yield b'G54:'+apertures[selection[1]]
        else:
            require(not line.startswith((b'%ADD',b'G54')) and not re.search(rb'D[1-9]\d+\*',line),'光圈语法不受支持')
            yield line


def manufacturing(path):
    date = rb'(?m)^((?:G04 |;)EasyEDA Pro(?: Client)? v[\d.]+, )\d{4}-\d\d-\d\d \d\d:\d\d:\d\d'
    with ZipFile(path) as z:
        names = [n for n in z.namelist() if n.startswith(('Gerber_', 'Drill_'))]
        require(not z.testzip() and len(names) == len(set(names)), '制造包损坏或重名')
        for ext in ('.GTL','.GBL','.GTS','.GBS','.GTO','.GKO','.GTP'):
            require(sum(n.endswith(ext) for n in names) == 1,'缺少制造层 '+ext)
        hashes = {}
        for name in names:
            raw = re.sub(date,rb'\1',z.read(name))
            if name.startswith('Gerber_'):
                raw = b'\n'.join(plot_commands(raw))
            require(len(raw) > 30, '空制造层 '+name)
            hashes[name] = sha256(raw).hexdigest()
    return hashes


def integrity(lines, vias):
    lengths, widths = Counter(), {}
    for net, _, x,y,u,v,width in lines:
        lengths[net] += math.hypot(u-x,v-y)
        widths[net] = min(width,widths.get(net,width))
    holes = Counter(n for n,x,y in vias)
    # Node partially overlapping diagonal runs on the same grid as the PCB readback.
    grid = [[n,layer,*(round(v*10000) for v in xy),width] for n,layer,*xy,width in lines]
    points = [[n,round(x*10000),round(y*10000)] for n,x,y in vias]
    def junctions(method):
        hits = ANGLES[method](grid,points)
        for hit in hits:
            hit['xy_mm'] = [v/10000 for v in hit['xy_mm']]
        return hits
    return dict(nets={n:dict(lengthMm=round(lengths[n],4),minWidthMm=round(widths[n],4),vias=holes[n])
                      for n in sorted(lengths)}, right=junctions('right_angle_bends'),acute=junctions('acute_junctions'))


def artwork(folder):
    # Reuse the existing arc linearisation and positive-polarity plot reader.
    sys.path.append(str(ROOT/'practice/555-native'))
    preview = runpy.run_path(str(ROOT/'practice/555-native/preview.py'))
    with ZipFile(folder/'Gerber.zip') as z:
        def read(name):
            return z.read('Gerber_'+name).decode()
        def mask(name):
            return [core.buffer(r) if r else core for core,r in PASTE['mask_openings'](read(name))]
        silk = preview['layer'](preview['linearize'](read('TopSilkscreenLayer.GTO')))
        return (silk,mask('TopSolderMaskLayer.GTS'),mask('BottomSolderMaskLayer.GBS'),mask('TopPasteMaskLayer.GTP'))


def dfm(folder, vias, via, drill, save_image=None):
    silk,top,bottom,paste = artwork(folder)
    require(top and paste and silk,'缺少焊盘、钢网或丝印数据')
    ink = unary_union(silk)
    silk_gap = min(g.distance(ink) for g in top)
    with ZipFile(folder/'Gerber.zip') as z:
        key = 'Drill_PTH_Through_Via.DRL'
        holes = list(PASTE['holes'](z.read(key).decode())) if key in z.namelist() else []
    expected = Counter((round(x,5),round(y,5),round(drill,5)) for _,x,y in vias)
    require(expected == Counter((p.x,p.y,d) for p,d in holes),'过孔钻孔导出与规划不符')
    def gap(shapes,radius):
        distances = [p.distance(g)-radius for p,_ in holes for g in shapes]
        return round(min(distances),6) if distances else None
    if save_image:
        render(save_image,[(top,'#edbd73'),(silk,'#f6ffff')],holes)
    return dict(holes=len(holes),paste=len(paste),silkToMaskMm=round(silk_gap,6),
                ringToMaskMm=gap(top+bottom,via/2), drillToPasteMm=gap(paste,drill/2))


def render(output, layers, holes):
    path, (w,h) = output
    scale = 3000/max(w,h)
    image = Image.new('RGB',(round((w+2)*scale),round((h+2)*scale)),'#f2f5f4')
    pen = ImageDraw.Draw(image)
    def at(x,y):
        return ((x+1)*scale,(y+1)*scale)
    pen.rectangle([at(0,0),at(w,h)],'#0b5044')
    for point,d in holes:
        pen.ellipse([at(point.x-d/2,point.y-d/2),at(point.x+d/2,point.y+d/2)],'#103d33')
    for shapes,color in layers:
        for geom in shapes:
            pen.polygon([at(x,y) for x,y in geom.exterior.coords],color)
    image.thumbnail((1680,1220), Image.Resampling.LANCZOS)
    image.save(path)


def models(folder, size):
    with ZipFile(folder/'assembly.obj.zip') as z:
        require(not z.testzip(),'三维文件损坏')
        colors = {}
        for line in z.read('Board.mtl').decode().splitlines():
            if line.startswith('newmtl '):
                key = line.split()[1]
            if line.startswith('Kd '):
                colors[key] = tuple(round(235*float(v))+15 for v in line.split()[1:])
        vertices,faces = [None],[]
        for line in z.read('Board.obj').decode().splitlines():
            if line.startswith('usemtl '):
                color = colors[line.split()[1]]
            if line.startswith('v '):
                vertices.append(tuple(map(float,line.split()[1:4])))
            if line.startswith('f '):
                pts = [vertices[int(p.split('/')[0])] for p in line.split()[1:]]
                height = sum(z for x,y,z in pts)/len(pts)
                if height > 0:
                    faces.append((height,color,pts))
    require(faces,'三维导出为空')
    with Image.open(folder/'silk.png') as board:
        w,h = size
        scale = 3000/max(w,h)
        image = board.resize((round((w+2)*scale),round((h+2)*scale)),Image.Resampling.LANCZOS)
    pen = ImageDraw.Draw(image)
    for height,color,pts in sorted(faces,key=lambda row:row[0]):
        pen.polygon([((x+1)*scale,(1-y)*scale) for x,y,z in pts],color)
    image.thumbnail((1680,1220),Image.Resampling.LANCZOS)
    image.save(folder/'assembly.png')
    return len(faces)
