"""Fixed return corridors for the X1-B, in mm, positive Y down."""
import math
import sys
import json
from x1 import OUT,PCB,load,save,REV_B,REV_C,REV
from verify import active
from copper import grid, xy, stamp, S

FIXED={'USB_DP','USB_DM','SD_CLK','SD_CK','BUCK_SW','HSE_IN','HSE_OUT','LSE_IN','LSE_OUT'}
LAYERS=[(1,.035,None),(361,.0994,'3313'),(15,.0152,None),(362,1.265,'FR4'),
        (16,.0152,None),(363,.0994,'3313'),(2,.035,None)]


def critical(board):
    def trace(net,layer,width,*points,protect=False):
        for p,q in zip(points,points[1:]):
            dx=q[0]-p[0];dy=q[1]-p[1]
            assert min(abs(dx),abs(dy),abs(abs(dx)-abs(dy)))<.001,(net,p,q)
            board.segment(net,layer,p,q,width)
            if protect:
                steps=max(1,round(math.dist(p,q)*S))
                for i in range(steps+1):
                    x=p[0]+dx*i/steps;y=p[1]+dy*i/steps
                    stamp(board.maps,x,y,0.,0.,.43,-1,2 if layer==1 else 4,True)
    trace('USB_DP',0,.17,(25.25,6.55),(25.25,5.9),(25.5,5.65),(26,5.65),(26.25,5.9),(26.25,6.55),protect=True)
    trace('USB_DM',0,.17,(25.75,6.55),(25.75,7.25),(26,7.5),(26.5,7.5),(26.75,7.25),(26.75,6.55),protect=True)
    for n,x,u,pin in [('USB_DP',25.05,25.755,25.25),('USB_DM',26.95,26.245,26.75)]:
        trace(n,0,.17,(pin,6.55),(pin,8.15),(x,8.35),(x,12.2),(u,12.905),(u,16.8),protect=True)
    # VBUS exits through the middle of the flow-through ESD device, clear of both anti-pads.
    board.via('USB_5V',26,10.05)
    trace('USB_5V',0,.3,(26,9.15),(26,10.05))
    board.via('GND',26,12.37)
    for ref,x,y in [('C12.2',37.65,19.75),('J3.6',44.65,15.6),('C27.2',47.6,19.65),('C7.2',36.55,26.95),
                    ('U1.18',32.45,25.75),('U1.63',23.55,25.75),('J3.14',37.6,17.9)]:
        if board.maps[3,grid(x,y)]!=0:
            _,x,y=min((i*i+j*j,x+i/S,y+j/S) for i in range(-17,18) for j in range(-17,18)
                      if not board.maps[3,grid(x+i/S,y+j/S)])
        assert math.dist(board.coords[ref],(x,y))<1.6,ref
        board.via('GND',x,y)
        a,c=board.coords[ref]
        stamp(board.maps,(a+x)/2,(c+y)/2,abs(a-x)/2,abs(c-y)/2,.08,board.ids['GND'],0,True)
    trace('SD_CLK',0,.18,(22.3,20.75),(20.8,20.75),protect=True)
    trace('SD_CK',0,.16,(19.3,20.75),(19.3,19.85),protect=True)
    board.via('SD_CK',19.3,19.85)
    trace('SD_CK',1,.16,(19.3,19.85),(24.2,19.85),(28.8,15.25),(42.1,15.25),(43.55,13.8),protect=True)
    board.via('SD_CK',43.55,13.8)
    trace('SD_CK',0,.16,(43.55,13.8),(43.55,16.7),protect=True)
    trace('BUCK_SW',0,.38,(13.85,9.25),(13.35,9.25),(13,9.6),(11.8,9.6))
    trace('VCC_3V3',0,.55,(8.6,9.6),(8.6,7.25),(9.2,6.65))
    trace('VCC_3V3',0,.55,(8.6,9.6),(7.55,8.55),(7.55,8.25))
    trace('VCC_3V3',0,.17,(13.85,8.75),(13.25,8.75),(12.96,8.46),(12.96,6.41),(11.8,5.25),(9.2,5.25),(9.2,6.65))
    board.fixed=list(board.lines)


def ties(board,only):
    def route(n):
        points=list(board.nodes[n]);done=[points.pop(0)]
        while points:
            _,a,b=min((math.dist(xy(a[1]),xy(b[1])),a,b) for a in done for b in points)
            points.remove(b);done.append(b)
            if a[2]:a,b=b,a
            width=2 if n in ('SYS_5V','EXT_5V','USB_5V','SD_VCC') else 1 if n.startswith(('HSE','LSE','VCAP','VDDA')) else 0
            if not board.link(n,a[1],b[1],width,2 if b[2] else 0):board.errors.append((n,a[0],b[0]))
    if only is not None:
        for n in only:route(n)
        return
    skip=FIXED|{'GND','VCC_3V3'}
    for n in ('HSE_IN','HSE_OUT','LSE_IN','LSE_OUT','USB_5V','PRIORITY','BUCK_SW','SYS_5V','EXT_5V','VCAP1','VCAP2','VDDA'):
        if n!='BUCK_SW':route(n)
        skip.add(n)
    for ref,k,hole in board.nodes['VCC_3V3']:
        if ref in ('L1.2','U4.6'):continue
        if not hole and not board.link('VCC_3V3',k,k,2,1):board.errors.append(('VCC_3V3',ref))
    for n in sys.argv[1:]:
        if n not in skip:route(n);skip.add(n)
    def size(n):
        nodes=board.nodes[n]
        return max(math.dist(xy(a[1]),xy(b[1])) for a in nodes for b in nodes)
    for n in sorted((n for n in board.nodes if n not in skip),key=size):route(n)


def finish():
    data=load(OUT/'paths.json')
    assert not data['failed']
    data['vias']=[v for v in data['vias'] if v[0]!='LSE_OUT']
    data['lines']=[a for a in data['lines'] if a[0]!='LSE_OUT']
    pts=[(25.75,28.2),(25.75,28.95),(24.7,30),(24.7,31.15),(24.6,31.25),(24.6,33.65)]
    for a,b in zip(pts,pts[1:]):data['lines'].append(['LSE_OUT',1,*a,*b,.14])
    # Merge exact retraces of power/branch lines, retaining the primary direction.
    merged={}
    for a in data['lines']:
        key=(a[0],a[1],*sorted([tuple(a[2:4]),tuple(a[4:6])]))
        if key not in merged or a[-1]>merged[key][-1]:merged[key]=a
    data['lines']=list(merged.values())
    save(OUT/'finished.json',data)


def physical(payload):
    # CLI 4.1.128 writes the same mil scale as its generated 1.38 mil foils.
    # Stack thicknesses below are the values displayed in the JLC template (mm).
    rows=[];doc=None;ticket=0
    for raw in payload.splitlines():
        header,body=raw.split(b'||',1);h=json.loads(header)
        if h['type']=='DOCHEAD':doc=json.loads(body.removesuffix(b'|'))['docType']
        if doc=='PCB':
            ticket=max(ticket,h['ticket'])
            if h['type']=='LAYER_PHYS' and json.loads(h['id'])[1] in (1,2,15,16,361,362,363):continue
        rows.append(raw)
    for idx,(layer,mm,material) in enumerate(LAYERS):
        ticket+=1
        head=dict(type='LAYER_PHYS',ticket=ticket,id=f'["LAYER_PHYS",{layer}]')
        body=dict(material=material,thickness=round(mm/.0254,3),permittivity=None,lossTangent=None,
                  isKeepIsland=True,zIndex=1000+idx if layer!=2 else 9000)
        rows.append(('||'.join(json.dumps(d,separators=(',',':')) for d in (head,body))+'|').encode())
    return b'\n'.join(rows)+b'\n'


def accept():
    from review import review
    if not REV_B or not __debug__:raise RuntimeError('Rev B checks require assertions enabled')
    evidence=review()
    assert evidence['bom_label_mismatch']=={} and evidence['U6_center_paste']==[]
    nets=evidence['nets']
    for name in ['USB_DP','USB_DM','HSE_IN','HSE_OUT','LSE_IN','LSE_OUT']:
        assert not nets[name]['via_xy_gnd_distance_mm'] and list(nets[name]['layers_mm'])==[1],name
    for name in ['USB_DP','USB_DM']:
        assert nets[name]['over_void_mm2']==0 and nets[name]['width_mm']==[.17]
    for name in ['SD_CLK','SD_CK']:
        assert nets[name]['void_outside_own_via_065_mm']==0
    if REV_C:
        for name in ('LSE_IN','LSE_OUT','HSE_IN','HSE_OUT'):
            assert not nets[name]['void_layer_length_midpoint'],name
    assert nets['SD_CLK']['length_mm']<=1.6
    assert evidence['distances_mm']['U1.64-C25.1']<3
    phys=[];pair={};doc=None;current={}
    # Replay primitive tombstones before auditing. PCB files include deletion
    # records whose empty bodies are not JSON and must not be parsed as objects.
    for row in PCB.read_text('utf8').splitlines():
        if not row:continue
        head,raw=row.removesuffix('|').split('||',1);meta=json.loads(head);kind=meta['type']
        if kind=='DOCHEAD':doc=json.loads(raw)['docType']
        if doc!='PCB' or kind not in ('LINE','LAYER_PHYS'):continue
        key=(kind,meta.get('id'))
        if raw:current[key]=json.loads(raw)
        else:current.pop(key,None)
    for (kind,ident),d in current.items():
        if kind=='LAYER_PHYS' and 1000<=d['zIndex']<=9000:
            phys.append((d['zIndex'],json.loads(ident)[1],d['thickness']))
        if kind=='LINE' and d.get('netName') in ('USB_DP','USB_DM') and abs(d['startY']-d['endY'])*.0254>3.8 and -d['startY']*.0254>12:
            pair[d['netName']]=d['startX']*.0254
    assert abs(pair['USB_DM']-pair['USB_DP']-.49)<.001
    assert [(i,t) for _,i,t in sorted(phys)]==[(i,round(mm/.0254,3)) for i,mm,_ in LAYERS]
    stack=dict(template='JLC04161H-3313',nominalBoardMm=1.6,templateFinishedMm=1.56,
               physicalLayerIdThicknessMmMaterial=LAYERS,rawPhysicalZIdThickness=sorted(phys),
               calculator='https://tools.jlc.com/jlcTools/index.html#/impedanceCalculatenew',
               manual='https://www.jlc.com/portal/server_guide_37381.html',checked='2026-12-12',
               mode='outer differential, L1 over L2, no coplanar model',outerOz=1,innerOz=.5,
               W1mm=.17,S1mm=.32,targetOhm=90,calculatorOhm=89.8039,measuredOhm=None)
    save(OUT/'stackup.json',stack);save(OUT/'electrical.json',evidence)
    print('Rev',REV,'checks passed:',stack['template'],pair)


if __name__=='__main__':
    if not REV_B:raise SystemExit('set BANYU_X1_REV=B')
    if '--check' in sys.argv:accept()
    else:finish()
