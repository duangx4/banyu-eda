"""X1: 50 um grid, guarded 45 degree paths between native pads. No EDA conversion."""
from collections import defaultdict
import math,heapq,sys
import numpy as np
from numba import njit
from x1 import OUT,load,save,REV_B,REV_C
from placement import LOC,HOLES
from design import contract

S=20
W,H=1201,901
N=W*H
RAD=(.07,.1,.15,.26)
VIA=.52
@njit(cache=True)
def stamp(a,x,y,w,h,r,net,side,guard):
    for iy in range(max(0,int((y-h-r-.5)*S)),min(H,int((y+h+r+.5)*S)+1)):
        dy=max(abs(iy/S-y)-h,0.)
        for ix in range(max(0,int((x-w-r-.5)*S)),min(W,int((x+w+r+.5)*S)+1)):
            dx=max(abs(ix/S-x)-w,0.)
            dist=math.sqrt(dx*dx+dy*dy)-r
            j=iy*W+ix
            for k in range(4):
                if dist>=RAD[k]+.163:continue
                if k==3:
                    a[3,j]=-1 if guard or a[3,j] not in (0,net) else net
                else:
                    for layer in range(3):
                        if side>=0 and layer!=side:continue
                        idx=j+layer*N
                        if a[k,idx]!=net:a[k,idx]=net if a[k,idx]==0 else -1

@njit(cache=True)
def pathfind(mask,via,net,start,target,goaltype,dist,prev,via_penalty=0):
    # goaltype 1: nearest legal supply via. 2: through target.
    dist[:]=100000000
    dist[start]=0;prev[start]=start
    queue=[(0,0,start)]
    tx=target%W;ty=target%N//W
    dxs=(1,1,0,-1,-1,-1,0,1);dys=(0,1,1,1,0,-1,-1,-1)
    while queue:
        _,g,u=heapq.heappop(queue)
        if g!=dist[u]:continue
        if (goaltype==1 and via[u%N] in (0,net)) or (goaltype!=1 and (u==target or (goaltype==2 and u%N==target%N))):
            result=[u]
            while u!=start:
                u=prev[u];result.append(u)
            return result
        x=u%W;y=u%N//W
        for d in range(10):
            if d>=8:
                if goaltype==1 or via[u%N] not in (0,net,-net-10):continue
                v=(u+(d-7)*N)%(3*N)
                ng=g+(760 if v//N!=2 else 1120)+via_penalty
                xx=x;yy=y
            else:
                xx=x+dxs[d];yy=y+dys[d]
                if xx<8 or xx>=W-8 or yy<8 or yy>=H-8:continue
                v=u+dxs[d]+dys[d]*W
                if mask[v]!=0 and mask[v]!=net:continue
                ng=g+10+4*(d%2)+4*(u//N==2)
                if prev[u]!=u and u-prev[u]!=v-u:ng+=58
            if ng>=dist[v]:continue
            dist[v]=ng;prev[v]=u
            dx=abs(xx-tx);dy=abs(yy-ty)
            cost=0 if goaltype==1 else (10*max(dx,dy)+4*min(dx,dy))
            heapq.heappush(queue,(ng+cost,ng,v))
    return [start-3*N]

def pads(allparts):
    expected=contract()
    for ref,t in allparts.items():
        assert t['model'] and abs(t['x']*.0254-LOC[ref][0])<.01,ref
        for no,net,x,y,angle,p,hole in t['pads']:
            assert not no or expected[ref][no]==net,(ref,no,net)
            if p[0]=='POLYGON':
                hole=None  # J1 combined contacts are top-layer polygons, not PTHs.
                coords=[v for v in p[1] if not isinstance(v,str)]
                w,h=[(max(coords[i::2])-min(coords[i::2]))*.0127 for i in range(2)]
            else:
                w,h=p[1]*.0127,p[2]*.0127
                if round(angle)%180:w,h=h,w
            r=min(w,h) if p[0] in ('OVAL','ELLIPSE') else 0
            yield ref+'.'+no,net,x*.0254,-y*.0254,w-r,h-r,r,bool(hole)

def grid(x,y):return round(x*S)+W*round(y*S)
def xy(k):return k%W/S,k%N//W/S

class Board:
    def __init__(self):
        self.maps=np.zeros((4,N*3),dtype=np.int16)
        self.dist=np.empty(N*3,dtype=np.int32);self.prev=np.empty_like(self.dist)
        self.ids=defaultdict(lambda:len(self.ids)+1);self.nodes=defaultdict(list)
        self.coords={};self.lines=[];self.vias=[];self.errors=[]
        self.pads=list(pads(load(OUT/'layout.json')['all']))
        for ref,net,x,y,w,h,r,hole in self.pads:
            key=self.ids[net] if net else -1
            stamp(self.maps,x,y,w,h,r,key,-1 if hole else 0,True)
            if net:self.nodes[net].append((ref,grid(x,y),hole))
            self.coords[ref]=(x,y)
            if ref.startswith('U1.') and net and net!='GND':
                # Reserve only the inner escape lane, never an added copper segment.
                dx,dy=28-x,22.5-y
                if abs(dx)>abs(dy):dy=0
                else:dx=0
                stamp(self.maps,x+dx*.21,y+dy*.21,0.,0.,.06,key,0,True)
        for x,y in HOLES:stamp(self.maps,x,y,0.,0.,2.5,-1,-1,True)
        for x in (23.1,28.9):stamp(self.maps,x,5.306,0.,0.,.46,-1,-1,True)
        v=self.maps[3,:N].reshape(H,W)
        v[:13,:]=v[-13:,:]=v[:,:13]=v[:,-13:]=-1
        self.earth=[(29.75,26.9),(40.35,22.6) if REV_C else (40.6,24.15),(43.8,19.5)]
        for ref,n in [('U5.12','IMU_CS'),('U5.13','IMU_SCK'),('U5.14','IMU_MOSI')]:
            x,y=self.coords[ref]
            stamp(self.maps,x,y+.63,0.,.38,.08,self.ids[n],0,True)
        for x,y in self.earth:
            assert self.maps[3,grid(x,y)]==0,(x,y)
            self.via('GND',x,y)
        for ref in ('U1.12','U5.7','C28.2'):
            x,y=self.coords[ref];a,b=self.earth[('U1.12','U5.7','C28.2').index(ref)]
            stamp(self.maps,(x+a)/2,(y+b)/2,abs(x-a)/2,abs(y-b)/2,.11,self.ids['GND'],0,True)
        if REV_B:
            from revb import critical
            critical(self)
    def via(self,n,x,y):
        if [n,x,y] in self.vias:return
        self.vias.append([n,x,y]);stamp(self.maps,x,y,0.,0.,VIA/2,self.ids[n],-1,True)
    def segment(self,n,side,a,b,w):
        if a==b:return
        self.lines.append([n,[1,2,16][side],*a,*b,w])
        x,y=a;dx=b[0]-x;dy=b[1]-y
        length=max(1,round(math.hypot(dx,dy)*S))
        for k in range(length+1):stamp(self.maps,x+dx*k/length,y+dy*k/length,0.,0.,w/2,self.ids[n],side,False)
    def link(self,n,a,b,width,kind=0):
        for name,x,y in self.vias:
            if name==n:self.maps[3,grid(x,y)]=-self.ids[n]-10
        for idx in range(width,-1,-1):
            p=pathfind(self.maps[idx],self.maps[3],self.ids[n],a,b,kind,self.dist,self.prev,getattr(self,'via_penalty',0))
            if p[0]>=0:break
        else:return False
        if kind==1:self.via(n,*xy(p[0]))
        start=0
        for i in range(1,len(p)):
            if abs(p[i]-p[i-1])>=N:
                self.via(n,*xy(p[i]));start=i
            elif i==len(p)-1 or p[i+1]-p[i]!=p[i]-p[i-1]:
                self.segment(n,p[i]//N,xy(p[start]),xy(p[i]),RAD[idx]*2);start=i
        return True
    def ties(self,only=None):
        if REV_B:
            from revb import ties
            return ties(self,only)
        for n in ('USB_DP','USB_DM'):
            if only is not None:continue
            # Match USB connector polarity at the TVS and the MCU.
            plus=n=='USB_DP';x=25.05 if plus else 26.95
            u=25.75 if plus else 26.25
            pts=[(x,11.45),(x,12.2),(u,12.9),(u,16.8)]
            for a,b in zip(pts,pts[1:]):self.segment(n,0,a,b,.18)
        order=['USB_DP','USB_DM','USB_5V','PRIORITY','BUCK_SW','SYS_5V','EXT_5V','HSE_IN','HSE_OUT','LSE_IN','LSE_OUT','VCAP1','VCAP2','VDDA']
        def edges(n):
            points=self.nodes[n][:];done=[points.pop(0)]
            while points:
                _,a,b=min((math.dist(xy(a[1]),xy(b[1])),a,b) for a in done for b in points)
                points.remove(b);done.append(b)
                yield a,b
        def connect(n,a,b):
            if a[2]:a,b=b,a
            if n in ('USB_DM','USB_DP') and ('U1.' in a[0] or 'U1.' in b[0]):return
            width=2 if n in ('SYS_5V','EXT_5V','BUCK_SW','USB_5V','SD_VCC') else 1 if n in order else 0
            if not self.link(n,a[1],b[1],width,2 if b[2] else 0):self.errors.append((n,a[0],b[0]))
        if only is not None:
            for n in only:
                if n=='VCC_3V3':raise ValueError(n)
                for a,b in edges(n):connect(n,a,b)
            return
        for n in order:
            for a,b in edges(n):connect(n,a,b)
        todo=[(n,a,b) for n in self.nodes if n not in order+['VCC_3V3','GND'] for a,b in edges(n)]
        urgent=sys.argv[1:]
        for n in urgent:
            for t,a,b in todo:
                if t==n:connect(n,a,b)
        for r,k,hole in self.nodes['VCC_3V3']:
            if not hole and not self.link('VCC_3V3',k,k,2,1):self.errors.append(('VCC_3V3',r))
        for n,a,b in sorted(todo,key=lambda t:math.dist(xy(t[1][1]),xy(t[2][1]))):
            if n not in urgent:connect(n,a,b)
    def retry(self,cycle):
        import random
        rng=random.Random(cycle)
        todo=list(dict.fromkeys(t[0] for t in self.errors if t[0]!='VCC_3V3'))
        rng.shuffle(todo)
        near=set()
        points=[self.coords[r] for e in self.errors for r in e[1:]]
        for n,layer,x,y,xx,yy,w in self.lines:
            if n in ('USB_DP','USB_DM','VCC_3V3','USB_5V','SYS_5V','EXT_5V','BUCK_SW') or n in todo:continue
            if any(min(math.dist(p,(x,y)),math.dist(p,(xx,yy)))<1.55+.35*(cycle%4) for p in points):near.add(n)
        near=sorted(near);rng.shuffle(near)
        if REV_B:
            from revb import FIXED
            near=[n for n in near if n not in FIXED]
        redo=set(todo+near);new=Board()
        for n,layer,x,y,xx,yy,w in self.lines:
            if REV_B and [n,layer,x,y,xx,yy,w] in new.fixed:continue
            if n not in redo:new.segment(n,[1,2,16].index(layer),(x,y),(xx,yy),w)
        for n,x,y in self.vias:
            if n not in redo:new.via(n,x,y)
        new.errors.extend(t for t in self.errors if t[0]=='VCC_3V3')
        new.ties(todo+near)
        return new
    def stitch(self):
        for ref,n,x,y,w,h,r,hole in self.pads:
            if n!='GND' or hole:continue
            if REV_B and any(name=='GND' and math.dist((x,y),(u,v))<1.35 for name,u,v in self.vias):continue
            if ref in ('U1.12','U5.7','U5.6','C28.2'):continue
            i,j=round(x*S),round(y*S)
            search=self.maps[3,:N].reshape(H,W)
            y0=max(0,j-45);x0=max(0,i-45)
            yy,xx=np.where(np.isin(search[y0:j+46,x0:i+46],[0,self.ids['GND']]))
            if not len(xx):continue
            xx+=x0;yy+=y0
            d=(xx-i)**2+(yy-j)**2
            best=int(d.argmin());self.via('GND',xx[best]/S,yy[best]/S)

def finish(data):
    lines=data['lines']
    old=['SPI_SCK',1,48.55,15.5,31.9,15.5,.14]
    if old not in lines:raise ValueError('review SD shield escape')
    lines.remove(old)
    path=[(48.55,15.5),(39.8,15.5),(38.75,14.45),(36.5,14.45),(35.45,15.5),(31.9,15.5)]
    lines.extend(['SPI_SCK',1,*a,*b,.14] for a,b in zip(path,path[1:]))
    data['vias'].append(['GND',32.05,26.0])
    for net,x in [('NRST',23),('USER_N',32)]:
        lines.remove([net,1,x,41.55,x,37.85,.14])
        lines.append([net,1,x,37.85,x+6,37.85,.14])
        data['vias'].append(['GND',x,40.75])
    save(OUT/'finished.json',data)

if __name__=='__main__' and '--finish' in sys.argv:
    finish(load(OUT/'paths.json'))
elif __name__=='__main__':
    board=Board();board.ties();best=board
    for i in range(25):
        print(i,len(board.errors),[e[0] for e in board.errors],flush=True)
        if not board.errors:break
        board=board.retry(i)
        if len(board.errors)<len(best.errors):best=board
        if len(board.errors)>len(best.errors)+1:board=best
    board=best;board.stitch()
    save(OUT/'paths.json',dict(lines=board.lines,vias=board.vias,failed=board.errors))
    print(len(board.lines),len(board.vias),board.errors)
