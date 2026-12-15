"""Measure actual X1 copper, using reference planes rather than design intent."""
from collections import Counter
from zipfile import ZipFile
import re,math
from shapely.geometry import LineString,box,Point
from shapely.ops import unary_union
from x1 import OUT,PCB,load,save,REV_C
from verify import active
from review import plane
from component_rules import MEMS,SPI
from package_rules import via_intrusions

def fills(z,suffix):
    raw=z.read('Gerber_'+suffix).decode()
    section=raw.split('G04 Copper Start*')[1].split('G04 Copper End*')[0]
    sets=re.findall(r'G36\*(.*?)G37\*',section,re.S)
    assert sets and '%LPC' not in section
    return unary_union([plane('%FSLAX45Y45*%\n%MOMM*%\nG36*'+s+'G37*') for s in sets])

def inspect(folder,pcb):
    items=active(pcb,'PCB');body=box(*MEMS);core=box(39.8,23.85,41.4,24.95)
    traces=[(v['netName'],v['layerId'],LineString([(v[k+'X']*.0254,-v[k+'Y']*.0254) for k in ('start','end')]),v['width']*.0254) for key,v in items if key=='LINE']
    vias=[(v['netName'],Point(v['centerX']*.0254,-v['centerY']*.0254),v['viaDiameter']*.0127) for k,v in items if k=='VIA']
    right=Counter(n for n,p,_ in vias if p.x>=30)
    power=sum(right[n] for n in ('VCC_3V3','SD_VCC','SYS_5V','USB_5V','EXT_5V','VDDA','VBAT'))
    counts=Counter(n for n,_,_ in vias)
    out=dict(vias=len(vias),right=sum(right.values()),gnd=right['GND'],power=power,other=sum(right.values())-right['GND']-power,
        signals={n:counts[n] for n in (*SPI,'SD_CMD','SD_D0','SD_D3','SD_CD','SD_EN','NRST','USB_5V')},
        imuHoles=[[n,round(p.x,3),round(p.y,3)] for n,p in via_intrusions(body,vias)],
        imuCoreTracks=sorted(set(n for n,_,s,w in traces if s.distance(core)<w/2)),
        unrelated=sorted(set(n for n,l,s,w in traces if s.distance(body)<w/2 and (l!=1 or n not in (*SPI,'IMU_INT','IMU_RDY','VCC_3V3')))))
    hse=unary_union([s for n,_,s,w in traces if n.startswith('HSE')]);lse=unary_union([s for n,_,s,w in traces if n.startswith('LSE')])
    out['xtalCenterMm']=round(hse.distance(lse),4)
    out['xtalCrossings']=sorted(set(n for n,l,s,w in traces if not n.startswith(('HSE','LSE')) and s.intersects(box(21.6,30.1,29.3,35.5))))
    with ZipFile(folder/'Gerber.zip') as z:
        layers=[fills(z,k) for k in ('TopLayer.GTL','InnerLayer1.G1','InnerLayer2.G2','BottomLayer.GBL')]
        out['imuPourAreaMm2']=[round(body.intersection(p).area,5) for p in layers]
        out['xtalCopperMm2']=round(layers[0].intersection(box(21.4,30,29.35,35.65)).area,3)
        out['shieldPoints']=[layers[0].covers(Point(x,y)) for x,y in [(25.2,32.62),(25.2,35.6),(22.2,34.25),(26,35.65)]]
        out['usbLocalFill']=any(k=='FILL' and v['netName']=='USB_5V' for k,v in items)
    return out

if __name__=='__main__':
    assert REV_C
    for version in ('X1-B','X1-B1',OUT.name):
        folder=OUT.parent/version
        result=inspect(folder,next(folder.glob('*/pcb/PCB1.epcb2')))
        print(version,result)
        if folder==OUT:save(OUT/'component-audit.json',result)
