"""X1-C component constraints and native pad escape routing. Units mm."""
from x1 import OUT,REV_C,load,save
from copper import Board,grid,stamp,xy,S,W,N
import math,sys
from revb import ties

MEMS=(39.1,23.15,42.1,25.65)
SPI=('IMU_MOSI','IMU_MISO','IMU_SCK','IMU_CS')


def route():
    if not REV_C:raise ValueError('C only')
    baseline=load(OUT.parent/'X1-B1/b1-paths.json')
    redo=set(SPI)|{'SD_EN','SD_D3','SD_CMD','SD_D0','USER_N','NRST'}
    data=dict(lines=[r for r in baseline['lines'] if r[0] not in redo],
              vias=[r for r in baseline['vias'] if r[0] not in redo],failed=[])
    data['vias'].remove(['GND',40.6,24.15]);data['vias'].append(['GND',40.35,22.6])
    data['vias'].remove(['VCC_3V3',39.35,23.05]);data['vias'].append(['VCC_3V3',38.65,23.65])
    for a in data['lines']:
        if a[0]=='VCC_3V3' and a[2:4]==[39.35,23.05]:a[2:4]=[38.65,23.65]
    b=Board()
    for n,l,x,y,u,v,w in data['lines']:b.segment(n,[1,2,16].index(l),(x,y),(u,v),w)
    for n,x,y in data['vias']:b.via(n,x,y)
    # Keep unrelated routes and full annular rings out of the body on every layer.
    def forbid(rect,via_margin):
        l,t,r,bot=rect
        for side in range(3):
            b.maps[:3,side*N:(side+1)*N].reshape(3,-1,W)[:,round(t*S):round(bot*S)+1,round(l*S):round(r*S)+1]=-1
        b.maps[3,:N].reshape(-1,W)[round((t-via_margin)*S):round((bot+via_margin)*S)+1,round((l-via_margin)*S):round((r+via_margin)*S)+1]=-1
    forbid((38.97,23.02,42.23,25.78),.22)
    forbid((21.4,30,29.35,35.65),.32)
    for ref,n,end in [('U5.12','IMU_CS',(40.1,26)),('U5.13','IMU_SCK',(40.6,26)),
                      ('U5.14','IMU_MOSI',(41.1,26)),('U5.1','IMU_MISO',(42.45,25.15))]:
        row=next(t for t in b.nodes[n] if t[0]==ref)
        b.nodes[n].remove(row);b.nodes[n].append((ref,grid(*end),False))
        b.segment(n,0,xy(row[1]),end,.14)
    from itertools import permutations
    maps=b.maps.copy();lines=b.lines.copy();vias=b.vias.copy();best=None
    for order in permutations(SPI):
        b.maps[:]=maps;b.lines=lines.copy();b.vias=vias.copy();b.errors=[]
        ties(b,order)
        if b.errors:continue
        ties(b,['USER_N','NRST','SD_EN','SD_CMD','SD_D3','SD_D0'])
        if b.errors:continue
        chosen=[r for r in b.lines if r[0] in redo];holes=[r for r in b.vias if r[0] in redo]
        score=(sum(r[0] in SPI for r in holes),len(holes),sum(math.dist(r[2:4],r[4:6]) for r in chosen))
        if best is None or score<best:
            best=score
            print(order,score,flush=True)
            save(OUT/'c-paths.json',dict(lines=data['lines']+chosen,vias=data['vias']+holes,failed=[]))
    if best is None:raise ValueError('no legal escape')

def refine():
    old=OUT/'search.json'
    if not old.exists():save(old,load(OUT/'c-paths.json'))
    d=load(old);lines=d['lines'];vias=d['vias']
    def path(net,side,width,*pts):
        lines.extend([net,side,*a,*b,width] for a,b in zip(pts,pts[1:]))
    lines.remove(['USB_5V',1,18.45,4.2,23.1,4.2,.48])
    path('USB_5V',1,.30,(18.45,4.2),(20,4.2))
    path('USB_5V',1,.48,(20,4.2),(23.10,4.2))
    lines[:]=[a for a in lines if not (a[0]=='SD_CMD' and (a[1]==16 or (a[1]==1 and a[2]==34.15)))]
    vias.remove(['SD_CMD',34.15,11.8])
    path('SD_CMD',2,.14,(34.35,13.85),(34.6,13.6),(38.65,13.6),(38.85,13.8),(39.55,13.8))
    # Keep the two oscillators on L1. Fan the outer pair apart immediately past the pins.
    lines[:]=[a for a in lines if not (a[0]=='HSE_IN' and a[3]<32)]
    path('HSE_IN',1,.16,(26.25,28.2),(26.25,29.1),(25.6,29.75),(25.6,31.65),(26.5,32.55),(26.55,32.55))
    lines[:]=[a for a in lines if not (a[0]=='LSE_OUT' and a[3]<30)]
    path('LSE_OUT',1,.14,(25.75,28.2),(25.75,28.95),(24.7,30))
    for x,y in [(25.2,32.62),(25.2,35.6),(22.2,34.25),(26,35.65)]:
        vias.append(['GND',x,y])
    # Join the card-detect branches on the bottom side of the same via.
    for p in [('SD_CD',2,33.85,14.35,33.1,13.6,.14),('SD_CD',1,33.1,13.6,32.5,13.6,.14),('SD_CD',1,32.5,13.6,32.25,13.35,.14)]:
        lines.remove(list(p))
    vias.remove(['SD_CD',33.1,13.6])
    path('SD_CD',16,.14,(33.85,14.35),(33.3,13.8),(33.3,12.3))
    save(OUT/'c-paths.json',d)

if __name__=='__main__':
    if not REV_C:raise SystemExit('C only')
    if '--refine' in sys.argv:refine()
    else:route()
