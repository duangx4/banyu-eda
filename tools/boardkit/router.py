'''Two-layer routing adapted from practice/B05/copper.py. No fixed board, pin or signal names.'''
from collections import defaultdict
import heapq
import math

import numpy as np
from numba import njit

from .design import require

S = 20  # cells per millimetre
MIL = .0254


class RouteError(ValueError):
    def __init__(self, reason, net, a, b):
        super().__init__(f'{reason} {net} {(a,b)}')
        self.net = net
        self.ends = [a,b]


@njit(cache=True)
def stamp(mask, radii, width, height, x, y, dx, dy, radius, net, side, block_hole, gap):
    n = width*height
    reach = radius + gap + radii.max()
    for iy in range(max(0,int((y-dy-reach)*S)),min(height,int((y+dy+reach)*S)+1)):
        by = max(0.,abs(iy/S-y)-dy)
        for ix in range(max(0,int((x-dx-reach)*S)),min(width,int((x+dx+reach)*S)+1)):
            bx = max(0.,abs(ix/S-x)-dx)
            dist = math.sqrt(bx*bx+by*by)-radius-gap
            j = iy*width+ix
            for k in range(len(radii)):
                if dist >= radii[k]:
                    continue
                if k == len(radii)-1:
                    if block_hole or mask[k,j] not in (0,net):
                        mask[k,j] = -1
                    else:
                        mask[k,j] = net
                else:
                    for layer in range(2):
                        if side != -1 and layer != side:
                            continue
                        index = j+layer*n
                        if mask[k,index] != net:
                            mask[k,index] = net if mask[k,index] == 0 else -1


@njit(cache=True)
def find(mask, via, w, h, net, start, target, mode, dist, prev, edge):
    # 1 finds the nearest legal plane via. 2 accepts either side of a through-hole target.
    n = w*h
    dist[:] = 100000000
    dist[start] = 0
    prev[start] = start
    q = [(0,0,start)]
    tx, ty = target%w, target//w
    sx, sy = (1,1,0,-1,-1,-1,0,1), (0,1,1,1,0,-1,-1,-1)
    while q:
        _, g, u = heapq.heappop(q)
        if g != dist[u]:
            continue
        if (mode == 1 and via[u%n] in (0,net)) or (mode != 1 and (u == target or (mode == 2 and u%n == target))):
            result = [u]
            while u != start:
                u = prev[u]
                result.append(u)
            return result
        x,y = u%w,u%n//w
        for d in range(9):
            if d == 8:
                if mode == 1 or via[u%n] not in (0,net):
                    continue
                v, xx, yy = (u+n)%(2*n), x, y
                ng = g+950
            else:
                xx, yy = x+sx[d], y+sy[d]
                if xx < edge or yy < edge or xx >= w-edge or yy >= h-edge:
                    continue
                v = u+sx[d]+sy[d]*w
                if mask[v] not in (0,net):
                    continue
                ng = g+10+4*(d%2)+2*(u//n)
                if prev[u] != u and u-prev[u] != v-u:
                    ng += 48
            if ng >= dist[v]:
                continue
            dist[v], prev[v] = ng, u
            a,b = abs(xx-tx),abs(yy-ty)
            heuristic = 0 if mode == 1 else 10*max(a,b)+4*min(a,b)
            heapq.heappush(q,(ng+heuristic,ng,v))
    return [-1]


def pads(actual):
    for ref, part in actual.items():
        for pin, net, x, y, angle, shape, hole in part['pads']:
            require(shape[0] in ('OVAL','ELLIPSE','RECT') and abs(angle/90-round(angle/90)) < .0001,
                    '布线暂不支持此焊盘 '+ref)
            a,b = shape[1]*MIL/2,shape[2]*MIL/2
            if round(angle)%180:
                a,b = b,a
            radius = min(a,b) if shape[0] in ('OVAL','ELLIPSE') else 0.
            yield ref+'.'+pin,net,x*MIL,-y*MIL,a-radius,b-radius,radius,bool(hole)


class Router:
    def __init__(self, data, actual):
        self.data = data
        self.widths = data.get('widths',{})
        self.w,self.h = [round(n*S)+1 for n in data['size']]
        self.n = self.w*self.h
        self.gap = data.get('clearance',.19)
        self.via, self.drill = data.get('via',.6),data.get('drill',.3)
        require(.17 <= self.gap <= 1 and .25 <= self.drill <= self.via-.22 <= 1, '线距或孔径超出支持范围')
        self.sizes = sorted({.18,*self.widths.values()})
        require(self.n*(1+len(self.sizes)) <= 36000000, '当前网格内存预算不足')
        self.radii = np.array(self.sizes+[self.via])/2
        self.mask = np.zeros((len(self.radii),2*self.n),dtype=np.int32)
        self.dist = np.empty(2*self.n,dtype=np.int32)
        self.prev = np.empty_like(self.dist)
        self.ids = defaultdict(lambda:len(self.ids)+1)
        self.nodes = defaultdict(list)
        self.lines,self.vias = [],[]
        border = math.ceil((.35+self.via/2)*S)
        holes = self.mask[-1,:self.n].reshape(self.h,self.w)
        holes[:border,:] = holes[-border:,:] = holes[:,:border] = holes[:,-border:] = -1
        for x,y,w,h in data.get('keepouts',[]):
            self.mark(x+w/2,y+h/2,w/2,h/2,0.,-1,-1,True)
        for ref,net,x,y,a,b,r,through in pads(actual):
            require(a+r+.25 < x < data['size'][0]-a-r-.25 and b+r+.25 < y < data['size'][1]-b-r-.25,
                    '焊盘越界 '+ref)
            self.mark(x,y,a,b,r,self.ids[net] if net else -1,-1 if through else 0,True)
            if net:
                self.nodes[net].append((ref,round(x*S)+round(y*S)*self.w,through))

    def mark(self,*args):
        stamp(self.mask,self.radii,self.w,self.h,*args,self.gap)

    def xy(self,k):
        return (k%self.w/S, k%self.n//self.w/S)

    def hole(self,net,x,y):
        self.vias.append([net,x,y])
        self.mark(x,y,0.,0.,self.via/2,self.ids[net],-1,True)

    def line(self,net,layer,x,y,a,b,width):
        if (x,y) == (a,b):
            return
        self.lines.append([net,layer,x,y,a,b,width])
        steps = math.ceil(math.hypot(a-x,b-y)*S)
        for i in range(steps+1):
            self.mark(x+(a-x)*i/steps,y+(b-y)*i/steps,0.,0.,width/2,self.ids[net],layer-1,False)

    def attach(self,route,trunk,mask,net):
        # Slide the tee by up to 0.6 mm if a diagonal approach would leave a narrow fork.
        directions = {x+y*self.w:(x,y) for x in (-1,0,1) for y in (-1,0,1) if x or y}
        border = math.ceil((.35+self.widths.get(net,.18)/2)*S)
        def square(end,step):
            x,y = directions[step]
            return all(x*a+y*b>=0 for d,(a,b) in directions.items() if end+d in trunk)
        if len(route)<3 or route[-1]-route[-2] not in directions or square(route[-1],route[-1]-route[-2]):
            return route
        for back in range(1,min(13,len(route)-1)):
            start = route[-1-back]
            previous = start-route[-2-back]
            if previous not in directions or start//self.n!=route[-1]//self.n:
                break
            x,y = directions[previous]
            for step,(a,b) in directions.items():
                if x*a+y*b<=0:
                    continue
                for distance in range(1,back+1):
                    p = start+step*distance
                    if not (border<=p%self.w<self.w-border and border<=p%self.n//self.w<self.h-border):
                        break
                    if mask[p] not in (0,self.ids[net]):
                        break
                    if p in trunk:
                        if square(p,step):
                            return list(route[:-back])+[start+step*j for j in range(1,distance+1)]
                        break
        return route

    def link(self,net,a,b,mode,trunk=None,reverse=False):
        width = self.widths.get(net,.18)
        mask = self.mask[self.sizes.index(width)]
        if mask[a] not in (0,self.ids[net]) or (mode != 1 and mask[b] not in (0,self.ids[net])):
            raise RouteError('指定线宽不能引出',net,self.xy(a),self.xy(b))
        route = find(mask,self.mask[-1],self.w,self.h,self.ids[net],a,b,mode,self.dist,self.prev,
                     math.ceil((.35+width/2)*S))
        if route[0] < 0:
            raise RouteError('未找到合法路径',net,self.xy(a),self.xy(b))
        if trunk is not None:
            # find() returns the target first. Stop a new branch at the existing copper on its layer.
            if reverse:
                route = route[::-1]
            for i,p in enumerate(route):
                if p in trunk:
                    route = self.attach(route[:i+1],trunk,mask,net)
                    break
            trunk.update(route)
        if mode == 1:
            self.hole(net,*self.xy(route[0]))
        begin = 0
        for i in range(1,len(route)):
            step = route[i]-route[i-1]
            if abs(step) == self.n:
                self.hole(net,*self.xy(route[i]))
                begin = i
            elif i == len(route)-1 or route[i+1]-route[i] != step:
                self.line(net,1+route[i]//self.n,*self.xy(route[begin]),*self.xy(route[i]),width)
                begin = i
        return route[0]

    def route(self, previous=None, only=None, start=0, *, star=False, join=False):
        ground = self.data['ground']
        anchors = {}
        order = list(dict.fromkeys([ground,*self.data.get('priority',[]),*sorted(self.nodes)]))
        if previous is not None:
            require(only and set(only) <= self.nodes.keys(), '必须指定真实的重布网络')
            require((previous['drill'],previous['via']) == (self.drill,self.via), '过孔规格已变化')
            for name,add in [('vias',self.hole),('lines',self.line)]:
                for row in previous[name]:
                    if row[0] not in only:
                        add(*row)
            order = [n for n in order if n in only]
        for net in order:
            nodes = sorted(self.nodes[net])
            require(len(nodes) >= 2, '缺少物理焊盘 '+net)
            if net == ground:
                for ref,a,pth in nodes:
                    anchors[ref] = a if pth else self.link(net,a,a,1)
                continue
            tree = [nodes.pop(start%len(nodes))]
            trunk = set() if join else None
            while nodes:
                if star:
                    a,b = tree[0],nodes[0]
                else:
                    _,a,b = min((math.dist(self.xy(a[1]),self.xy(b[1])),a,b) for a in tree for b in nodes)
                nodes.remove(b)
                tree.append(b)
                reverse = a[2]
                if reverse:
                    a,b = b,a
                start_node = a[1] + (self.n if star and a[2] and b[2] else 0)
                self.link(net,start_node,b[1],2 if b[2] else 0,trunk,reverse)
        # Bridge split ground islands between existing plated holes after signal routing.
        if anchors:
            for src,dst,layer in self.data.get('groundLinks',[]):
                require(src in anchors and dst in anchors and src!=dst and layer in (1,2),'地网连接点或起始层无效')
                self.link(ground,anchors[src]+(layer-1)*self.n,anchors[dst],2)
        w,h = self.data['size']
        return dict(lines=self.lines,vias=self.vias,drill=self.drill,via=self.via,ground=ground,pour=[.4,.4,w-.8,h-.8])


def optimize_routes(data,actual,route,only=None):
    from .fabrication import integrity
    envelopes = defaultdict(list)
    for ref,net,x,y,a,b,r,pth in pads(actual):
        envelopes[net].append((x,y,a,b,r,pth))

    def score(candidate,net):
        lines = [l for l in candidate['lines'] if l[0] == net]
        vias = [v for v in candidate['vias'] if v[0] == net]
        hits = integrity(lines,vias)
        outside = 0
        for hit in hits['acute']+hits['right']:
            u,v = hit['xy_mm']
            if not hit['at_via'] and not any((hit['layer']==1 or pth) and
                    math.hypot(max(abs(x-u)-a,0),max(abs(y-v)-b,0)) <= r for x,y,a,b,r,pth in envelopes[net]):
                outside += 1
        return outside,len(vias),hits['nets'][net]['lengthMm']

    history = {}
    for net in sorted(set(only or envelopes)-{data['ground'],''}):
        best = initial = score(route,net)
        if not initial[0]:
            continue
        count = len(envelopes[net])
        # A three-terminal net can tee at a pad instead of forming an acute fork on a track.
        candidates = [(i,False,False) for i in range(min(count,24))]
        if count == 3:
            candidates.extend((i,True,False) for i in range(3))
        if count>2:
            candidates.extend((i,False,True) for i in range(min(count,24)))
        for start,star,join in candidates:
            try:
                trial = Router(data,actual).route(route,[net],start,star=star,join=join)
            except ValueError:
                continue
            cost = score(trial,net)
            if cost < best and cost[1] <= initial[1]+1 and cost[2] <= initial[2]*1.10:
                best,route = cost,trial
            if best[0] == 0 and best[1] <= initial[1]:
                break
        history[net] = dict(before=initial,after=best)
    return route,history
