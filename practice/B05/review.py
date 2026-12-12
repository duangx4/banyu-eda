"""Offline X1 review. Millimetres from the upper left of the board, y down."""
from collections import defaultdict
import csv
from hashlib import sha256
import math
import re
from zipfile import ZipFile

from shapely.geometry import Polygon, Point, LineString, box
from shapely.ops import unary_union

from x1 import OUT, PRJ, PCB, SCH, load, save, REV_B
from verify import active, pins
from design import contract, catalog
from preview import linearize


def plane(raw):
    # Exact export dialect of this board: one keyhole contour and no clear polarity.
    if raw.count('G36*') != 1 or '%LPC' in raw or '%FSLAX45Y45*%' not in raw or '%MOMM*%' not in raw:
        raise ValueError('unexpected Gerber region or polarity')
    contour = linearize(raw.split('G36*')[1].split('G37*')[0])
    vertices = []
    for row in contour.strip().splitlines():
        m = re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0([12])\*', row)
        if not m or (m[3] == '2') != (not vertices):
            raise ValueError(row)
        vertices.append((int(m[1])/1e5, -int(m[2])/1e5))
    assert vertices[0] == vertices[-1]
    return Polygon(vertices).buffer(0)


def plot(gnd, pwr, tracks, vias):
    from PIL import Image, ImageDraw, ImageFont
    from pathlib import Path
    im=Image.new('RGB',(1800,1100),'#f5f5f0');pen=ImageDraw.Draw(im)
    def text(x,y,msg,size=21,ink='#122c3e'):
        path=Path('C:/Windows/Fonts/msyh.ttc')
        pen.text((x,y),msg,fill=ink,font=ImageFont.truetype(str(path),size))
    rev='B' if REV_B else 'A'
    text(45,23,f'BANYU  X1     /     REV {rev}      ·      参考平面复核',36)
    text(45,89,'深色：参考铜       浅色：避空       青色：信号中心线       红色：参考铜缺口       白圈：过孔',23)
    for n,(region,side,names,rect,title) in enumerate([
        (gnd,1,['USB_DP','USB_DM'],(21,5,31,18),'USB FS   /   顶层投影到 L2 地铜'),
        (pwr,2,['SD_CLK','SD_CK'],(18,8,46,26),'SDIO 时钟   /   底层投影到 L3 电源铜')]):
        x0,y0,x1,y1=rect
        scale=62 if not n else 34;ox=45 if not n else 765;oy=200
        def pt(x,y):return ox+(x-x0)*scale,oy+(y-y0)*scale
        text(ox,146,title,26)
        pen.rectangle([pt(x0,y0),pt(x1,y1)],fill='#d9e1e0')
        cut=region.intersection(box(*rect))
        for poly in getattr(cut,'geoms',[cut]):
            pen.polygon([pt(*p) for p in poly.exterior.coords],'#1f4050')
            for hole in poly.interiors:pen.polygon([pt(*p) for p in hole.coords],'#d9e1e0')
        for name in names:
            for l,line,w in tracks[name]:
                if l!=side:continue
                pen.line([pt(*p) for p in line.coords],'#62f1cd',max(5,int(w*scale)))
                missing=line.difference(region)
                for s in getattr(missing,'geoms',[missing]):
                    if s.length>.001:pen.line([pt(*p) for p in s.coords],'#ec4937',max(6,int(w*scale)))
        for name,vs in vias.items():
            for x,y in vs:
                if x0<x<x1 and y0<y<y1:
                    radius=.15*scale;u,v=pt(x,y)
                    pen.ellipse((u-radius,v-radius,u+radius,v+radius),outline='#ffffff',width=2)
        if not n and not REV_B:
            for x,y,t in [(25.2,14.85,'USB_DET'),(25.6,10.1,'USB_5V'),(27.3,7.85,'USB_5V')]:
                u,v=pt(x,y);u+=34 if x>27 else -142
                pen.rectangle((u-5,v-18,u+105,v+16),'#143143');text(u,v-14,t,20,'white')
        elif n:
            text(ox,843,'SD 时钟：R23 靠近 MCU，换层后参考 L3 电源铜。' if REV_B else 'SD_CLK 下方最长单段缺口 4.434 mm，中心约 (28.01, 18.09) mm。',23)
            text(ox,889,'仅显示底层时钟段。白圈附近包含信号本身换层所需的正常避空。',21)
            text(ox,934,'两图比例不同，坐标均以板框左上角为原点，向右、向下为正。',21)
    text(45,1030,f'来源：Rev {rev} 原生 PCB 走线与 G1 / G2 Gerber 铺铜区。仅反映几何覆盖，不代表回流电流密度。',22)
    im.save(OUT/'return-map.png')


def review():
    base = load(OUT/'verification.json')
    for name, digest in base['files'].items():
        assert sha256(next(PRJ.rglob(name)).read_bytes()).hexdigest() == digest
    assert pins(OUT, contract(), 'sch') == pins(OUT, contract(), 'pcb') == 356
    encoding='utf-16' if (OUT/'BOM.csv').read_bytes()[:2] in (b'\xff\xfe',b'\xfe\xff') else 'utf-8-sig'
    with (OUT/'BOM.csv').open(encoding=encoding, newline='') as f:
        bom = {ref:row for row in csv.DictReader(f, delimiter='\t') for ref in row['Designator'].split(',')}
    assert bom.keys() == catalog.keys()
    mismatches = {}
    text = [d for k,d in active(SCH, 'SCH_PAGE') if k=='TEXT']
    for ref, item in catalog.items():
        assert item['code'] == bom[ref]['Supplier Part']
        if ref[0] not in 'RC':continue
        value = bom[ref]['Value'].replace('Ω','R').replace('kR','k').removesuffix('F')
        x,y=item['xy']
        labels=[s['value'] for s in text if abs(s['x']-x)<16 and 30<s['y']-y<52]
        assert len(labels)==1,(ref,labels)
        if labels[0]!=value:
            mismatches[ref] = [labels[0],bom[ref]['Value']]
    items=active(PCB,'PCB')
    tracks=defaultdict(list);vias=defaultdict(list)
    def xy(d,pre):return (round(d[pre+'X']*.0254,5),round(-d[pre+'Y']*.0254,5))
    for k,d in items:
        if k=='LINE':tracks[d['netName']].append((d['layerId'],LineString([xy(d,'start'),xy(d,'end')]),round(d['width']*.0254,4)))
        if k=='VIA':vias[d['netName']].append(xy(d,'center'))
    assert sum(map(len,tracks.values()))==base['tracks'] and sum(map(len,vias.values()))==base['vias']
    with ZipFile(OUT/'Gerber.zip') as z:
        gnd,pwr=[plane(z.read(f'Gerber_InnerLayer{i}.G{i}').decode()) for i in (1,2)]
        paste=z.read('Gerber_TopPasteMaskLayer.GTP').decode()
    assert 2200<gnd.area<2700 and 1500<pwr.area<2700
    assert not any(gnd.contains(Point(p)) for n,vs in vias.items() if n!='GND' for p in vs)
    assert not any(pwr.contains(Point(p)) for n,vs in vias.items() if n!='VCC_3V3' for p in vs)
    allparts=load(OUT/'final.json')['all']
    pads={ref+'.'+num:(x*.0254,-y*.0254) for ref,c in allparts.items() for num,_,x,y,*_ in c['pads']}
    tools=dict(re.findall(r'%ADD(\d+)R,([0-9.X]+)\*%',paste))
    center=[];peripheral=set()
    for row in paste.splitlines():
        if m:=re.fullmatch(r'G54D(\d+)\*',row):tool=m[1]
        if m:=re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D03\*',row):
            pos=(int(m[1])/1e5,-int(m[2])/1e5)
            if math.dist(pos,pads['U6.5'])<.01:center.append(tools[tool])
            for i in range(1,5):
                if math.dist(pos,pads[f'U6.{i}'])<.01:peripheral.add(i)
    assert len(peripheral)==4
    report={'hash':base['files']['PCB1.epcb2'],'gerber':sha256((OUT/'Gerber.zip').read_bytes()).hexdigest(),
            'bom_label_mismatch':mismatches,'U6_center_paste':center,'U6_contact_paste':sorted(peripheral),
            'inner_pour_area_mm2':[round(a.area,3) for a in (gnd,pwr)],'nets':{},'distances_mm':{}}
    for a,b in [('U1.19','C7.1'),('U1.32','C8.1'),('U1.48','C9.1'),('U1.64','C6.1'),
                ('U1.13','C10.1'),('U1.13','C11.1'),('U4.2','C3.1'),('U4.6','C4.1'),('U4.6','C5.1'),
                ('U1.53','R23.1'),('U5.5','C21.1'),('U5.8','C23.1'),('U6.3','C24.1'),('U9.3','C35.1')]:
        report['distances_mm'][a+'-'+b]=round(math.dist(pads[a],pads[b]),3)
    for i in ('19','32','48','64'):
        report['distances_mm']['U1.'+i+'-C25.1']=round(math.dist(pads['U1.'+i],pads['C25.1']),3)
    for net,segments in sorted(tracks.items()):
        by_layer=defaultdict(float);gaps=[]
        via_zone=unary_union([Point(p).buffer(.65) for p in vias[net]])
        outside=0.
        for l,line,w in segments:
            by_layer[l]+=line.length
            region=pwr if l==2 else gnd
            missing=line.difference(region)
            outside+=missing.difference(via_zone).length
            for s in getattr(missing,'geoms',[missing]):
                if s.length<.001:continue
                gaps.append([l,round(s.length,4),*[round(v,3) for v in s.interpolate(.5,normalized=True).coords[0]]])
        transitions=[]
        for x,y in vias[net]:
            nearest=min(math.dist((x,y),p) for p in vias['GND'])
            transitions.append([x,y,round(nearest,3)])
        report['nets'][net]={'length_mm':round(sum(by_layer.values()),3),'layers_mm':{k:round(v,3) for k,v in by_layer.items()},'void_outside_own_via_065_mm':round(outside,3),
            'width_mm':sorted({w for _,_,w in segments}),'via_xy_gnd_distance_mm':transitions,'void_layer_length_midpoint':gaps}
    for n in ('USB_DP','USB_DM'):
        metal=unary_union([s.buffer(w/2) for l,s,w in tracks[n]])
        report['nets'][n]['over_void_mm2']=round(metal.difference(gnd).area,5)
        report['nets'][n]['nearest_void_mm']=round(metal.distance(gnd.boundary),4)
    plot(gnd,pwr,tracks,vias)
    return report


if __name__=='__main__':
    result=review(); save(OUT/'electrical.json',result)
    print({k:v for k,v in result.items() if k!='nets'})
    for name in ('USB_DP','USB_DM','SD_CLK','SD_CK','IMU_SCK','SPI_SCK','CAN_H','CAN_L','HSE_OUT','LSE_OUT','SYS_5V','USB_5V'):
        n=result['nets'][name];print(name,n['layers_mm'],len(n['via_xy_gnd_distance_mm']),round(sum(g[1] for g in n['void_layer_length_midpoint']),3))
