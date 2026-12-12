"""Named 555 routes. Points between pad anchors are in board mm, y down."""
from board import outline, LOC


def routing(parts,rev_b=False):
    positions=LOC
    if rev_b:
        from revb import LOC as positions
    pads={}
    for r,f in parts.items():
        x,y,a=positions[r]
        if abs(f['x']*.0254-x)>.005 or abs(f['y']*.0254+y)>.005 or (f['a']-a)%360:
            raise ValueError('Placement changed: '+r)
        for n,net,u,v,*_ in f['pads']:
            pads[r+'.'+n]=(net,(u*.0254,-v*.0254))
    lines=[]
    def trace(*points,width=.25,layer=1):
        nets={pads[k][0] for k in points if isinstance(k,str)}
        net,=nets
        if not net or net=='GND': raise ValueError(net)
        coords=[pads[k][1] if isinstance(k,str) else k for k in points]
        for (x,y),(u,v) in zip(coords,coords[1:]):
            if min(abs(x-u),abs(y-v),abs(abs(x-u)-abs(y-v)))>.01:
                raise ValueError((net,x,y,u,v))
            lines.append([net,layer,x/.0254,-y/.0254,u/.0254,-v/.0254,width/.0254])
    trace('J1.A5',(6.502,21.3),(5.9,20.698),'R1.1')
    trace('J1.B5',(7.501,21.3),(8.1,20.701),'R2.1')
    trace('J1.B9',(5.502,23.12),(6.18,23.798),(7.823,23.798),(8.501,23.12),'J1.A9',width=.4)
    trace('J1.A9',(8.501,21.6),(10.5,19.601),'C1.1',width=.38)
    trace('C1.1',(10.5,16.4),(10.551,16.349),'U1.4',width=.38)
    trace('U1.5','R3.1')
    trace('U1.3',(10.551,11.6),(10.5,11.549),'C2.1',width=.35)
    corner=15.02 if rev_b else 15.5
    trace('U1.3',(10.551,13.45),(11.101,14),(corner,14),(18.499,14+18.499-corner),'SW1.1',width=.35)
    if rev_b:
        trace('J2.1',(5.001,5.8),(6.201,7),(11.55,7),(15.8,11.25),
              (15.8,13.95),(21.001,19.151),'SW1.2',width=.4)
        trace('U2.5','C4.1')
    else:
        trace('J2.1',(5.001,5.8),(20.3,21.099),(21.001,21.099),width=.4,layer=2)
        trace((21.001,21.099),'SW1.2',width=.4)
        trace('U2.5',(19.401,9.65),(19.2,9.449),'C4.1')
    trace('U2.6',(21.2,12.065),(22.47,13.335),'U2.2')
    trace('U2.2',(26.15,13.335),(26.269,13.454),'R4.2')
    trace('R4.2',(28.25,13.454),(28.554,13.15),'C3.1')
    trace('U2.3',(26.1,12.065),(26.219,11.946),'R4.1')
    trace('R4.1',(27.249,10.9),(27.897,10.252),'R5.1')
    trace('R5.2',(30.2,9.601),(30.802,8.999),'C6.1')
    trace('C6.1',(31.707,7.9),(32.548,7.059),'R6.1')
    trace('C6.1',(31.707,10.2),(32.757,11.25),'U3.3')
    trace('U3.1',(36.45,11.25),(36.699,11.499),'D1.1')
    trace('U3.4',(32.95,13.851),(32.746,13.647),'R7.1')
    trace('U3.4',(33.65,13.2),(34.3,12.55),(36.85,12.55),'D1.2')
    if rev_b:
        trace('U2.8',(19.401,15.6),(19.75,15.949),'C5.1',width=.4)
        trace('U2.8',(17.7,14.605),(16.8,13.705),(16.8,8.15),(18.25,6.7),
              (22.8,6.7),(24.6,8.5),'U2.4',width=.3)
        trace('SW1.3',(23.5,20.45),(19.75,16.7),'C5.1',width=.4)
    else:
        trace('U2.8',(19.401,15.85),(19.299,15.952),'C5.1',width=.35)
        trace('U2.8',(17.5,14.605),(16.5,13.605),(16.5,10.6),(17.3,9.8),width=.3)
        trace('U2.4',(24.6,9.0),width=.3)
        trace('SW1.3',(23.5,21.45),(22.15,20.1),(20.4,20.1),(19.299,18.999),'C5.1',width=.35)
    trace('SW1.3',(24.7,23.099),(29.5,18.299),(34.4,18.299),(35.55,17.149),'C7.1',width=.35)
    trace('C7.1','U3.5',width=.35)
    if rev_b:
        return dict(lines=lines,vias=[['GND',x,y] for x,y in [
            (13.7,10.8),(12.5,18.55),(22.35,16.3),(25.95,15.3),(36,9),
            (33,15.95),(8,16.6),(18.35,7.85),(30.85,15.15)]],pour=outline(.45))
    vias=[['BAT_POS',21.001,21.099],['VCC_RUN',17.3,9.8],['VCC_RUN',24.6,9.0]]
    lines.append(['VCC_RUN',2,17.3/.0254,-9.8/.0254,18.1/.0254,-9/.0254,.3/.0254])
    lines.append(['VCC_RUN',2,18.1/.0254,-9/.0254,24.6/.0254,-9/.0254,.3/.0254])
    return dict(lines=lines,vias=vias+[['GND',x,y] for x,y in
        [(13.7,10.4),(12.5,18.95),(21.85,17.3),(25.95,15.3),(36,9),(33,16.3),(8,16.6)]],pour=outline(.45))
