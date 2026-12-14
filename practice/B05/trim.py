"""Shorten branches by reconnecting to points along existing same-net copper."""
from component_rules import MEMS,SPI
from x1 import OUT,REV_C,load,save
from copper import Board,S,N,W,grid,xy,stamp
from trace_angles import acute_junctions, introduced
import math

def length(lines):return sum(math.dist(a[2:4],a[4:6]) for a in lines)

def candidate_score(lines, vias, previous, old_count, old_length):
    total=length(lines)
    if len(vias)>=old_count or total>=old_length*1.2:return None
    if introduced(previous,acute_junctions(lines,vias)):return None
    # Prefer less disruption to L3 for equal via counts, then shorter routes.
    return len(vias),length(a for a in lines if a[1]==16),total

def rebuild(data,net):
    board=Board();board.via_penalty=1350
    for n,l,x,y,u,v,w in data['lines']:
        if n!=net:board.segment(n,[1,2,16].index(l),(x,y),(u,v),w)
    for n,x,y in data['vias']:
        if n!=net:board.via(n,x,y)
    for l,t,r,b in [(38.95,23,42.25,25.8),(21.4,30,29.35,35.65)]:
        for side in range(3):
            board.maps[:3,side*N:(side+1)*N].reshape(3,-1,W)[:,round(t*S):round(b*S)+1,round(l*S):round(r*S)+1]=-1
        board.maps[3,:N].reshape(-1,W)[round(t*S)-5:round(b*S)+6,round(l*S)-5:round(r*S)+6]=-1
    return board

def trim(data,n):
    old=[a for a in data['lines'] if a[0]==n];oldvias=[a for a in data['vias'] if a[0]==n]
    b=rebuild(data,n);links=b.nodes[n].copy()
    if n in SPI:
        ref,end={'IMU_CS':('U5.12',(40.1,26)),'IMU_SCK':('U5.13',(40.6,26)),
                 'IMU_MISO':('U5.1',(42.45,25.15)),'IMU_MOSI':('U5.14',(41.1,26))}[n]
        k=next(r for r in links if r[0]==ref);links.remove(k);links.append((ref,grid(*end),False));b.segment(n,0,xy(k[1]),end,.14)
    backup=b.maps.copy();base=len(b.lines);nv=len(b.vias)
    previous=acute_junctions(old,oldvias);old_length=length(old)
    best=None;chosen=None
    # Try the main connection first, then terminate each branch on the nearest tree segment.
    pairs=[(a,c) for a in links for c in links if a!=c and (len(links)<4 or a[0].startswith('U1.'))]
    for a,c in pairs:
        b.maps[:]=backup;del b.lines[base:];del b.vias[nv:]
        if not b.link(n,a[1],c[1],0,2 if c[2] else 0):continue
        left=[k for k in links if k not in (a,c)]
        while left:
            tree=[]
            for _,layer,x,y,u,v,_ in b.lines[base:]:
                steps=round(max(abs(x-u),abs(y-v))*S)
                if not steps:continue
                tree.extend((grid(x+(u-x)*i/steps,y+(v-y)*i/steps)+[1,2,16].index(layer)*N) for i in range(steps+1))
            if not tree:break
            _,k,t=min((math.dist(xy(k[1]),xy(t))+(3 if t>=N else 0),k,t) for k in left for t in tree)
            if not b.link(n,k[1],t,0):break
            left.remove(k)
        if left:continue
        ls=[a for a in b.lines if a[0]==n];vs=[a for a in b.vias if a[0]==n]
        score=candidate_score(ls,vs,previous,len(oldvias),old_length)
        if score is not None and (best is None or score<best):
            best=score;chosen=ls,vs
    if chosen:
        print(n,len(oldvias),best,flush=True)
        data['lines']=[a for a in data['lines'] if a[0]!=n]+chosen[0]
        data['vias']=[a for a in data['vias'] if a[0]!=n]+chosen[1]

if __name__=='__main__':
    assert REV_C
    base=OUT/'pre-trim.json'
    if not base.exists():save(base,load(OUT/'c-paths.json'))
    data=load(base)
    for n in ['SD_CMD','SD_CD','SD_D3','SD_D0','NRST','IMU_CS','IMU_MISO','IMU_MOSI','IMU_SCK','ADC_B','LED_RUN','SPI_CS','SD_EN']:
        trim(data,n)
    save(OUT/'trimmed.json',data)
