"""Native board artwork: sparse front legends, assembly map and underside pin guide."""
import hashlib,json,shutil
from x1 import OUT,PCB,SCH,load,save,cli,REV_B,REV_B1,REV_C
from placement import LOC
from copper import pads

def art():
    base=OUT/'copper.epcb2'
    if not base.exists():shutil.copy2(PCB,base)
    rows=[];doc=None;ticket=0
    for line in base.read_bytes().splitlines():
        if not line:continue
        h,body=line.removesuffix(b'|').split(b'||',1);head=json.loads(h);kind=head['type']
        if kind=='DOCHEAD':doc=json.loads(body)['docType']
        if doc=='FOOTPRINT' and kind=='META':title=json.loads(body)['title']
        if doc=='FOOTPRINT' and kind in ('POLY','FILL','STRING','LINE','ARC') and body and json.loads(body).get('layerId')==3:
            if title.startswith(('R0603','C0603','C0805','HDR-','IND-SMD','SD-SMD','LED0805','SW-SMD_JS','CRYSTAL-','USB-C_')):continue
        if doc=='PCB':
            ticket=max(ticket,head['ticket'])
            if kind=='ATTR' and body:
                a=json.loads(body)
                if a.get('valueVisible') or a.get('keyVisible'):
                    a.update(keyVisible=False,valueVisible=False)
                    body=json.dumps(a,ensure_ascii=False,separators=(',',':')).encode()
        rows.append(h+b'||'+body)
    def put(kind,layer,**kw):
        nonlocal ticket
        ticket+=1
        header=dict(type=kind,ticket=ticket,id=hashlib.sha256(f'legend:{ticket}'.encode()).hexdigest()[:16])
        d=dict(partitionId='',groupId=0,layerId=layer,locked=False,zIndex=-1,specialColor=None,**kw)
        rows.append('||'.join(json.dumps(t,separators=(',',':')) for t in (header,d)).encode())
    def mm(x):return round(x/.0254,4)
    def label(layer,s,x,y,size=27,angle=0):
        put('STRING',layer,text=s,x=mm(x),y=mm(-y),fontFamily='default',fontSize=size,strokeWidth=round(size*.16,2),bold=0,italic=0,origin='CENTER_MIDDLE',angle=angle,reverse=False,expansion=0,mirror=False)
    def box(layer,x,y,w,h):
        l,r=mm(x-w/2),mm(x+w/2);t,b=mm(-y+h/2),mm(-y-h/2)
        put('POLY',layer,netName='',width=3,path=[l,t,'L',r,t,r,b,l,b,l,t],polyType='NORMAL')
    from collections import defaultdict
    bounds=defaultdict(list)
    for name,net,x,y,w,h,r,through in pads(load(OUT/'board.json')):
        bounds[name.split('.')[0]].append((x-w-r,y-h-r,x+w+r,y+h+r))
    for ref,(x,y,a) in LOC.items():
        l,t,r,b=zip(*bounds[ref]);w=max(r)-min(l);h=max(b)-min(t)
        w,h={'BT1':(21.8,15.4),'J1':(9.9,7.9),'J3':(14.8,17.4),'SW3':(8.9,4.6),'SW1':(7,5.2),'SW2':(7,5.2)}.get(ref,(w+.06,h+.06))
        if ref in ('J6','J8','J5'):w=2.45
        if ref in ('J4','J7','J9'):h=2.45
        if ref.startswith(('R','C')):w,h=(1.8,.8) if w>h else (.8,1.8)
        w,h={'J1':(8.8,6.4),'J3':(13.7,13.6),'BT1':(16,15),'U1':(11.6,11.6),'J7':(9.5,1.6),'SW1':(6.6,4.4),'SW2':(6.6,4.4)}.get(ref,(w,h))
        if ref=='R9' and not REV_B1:y-=.2
        if REV_B and ref=='BT1':h=12.6
        if REV_B and ref=='R10':y-=.18
        if REV_B1:
            if ref=='BT1':x+=.56;w,h=15.8,14.9
            if ref=='J7':w,h=10.16,2.5
            if ref=='SW3':y+=2.7;w,h=8.9,5.5
        if ref=='C32' and not REV_B:y+=.48
        if ref=='C11' and not REV_B:y-=.22
        box(9,x,y,w,h)
        label(9,ref,x,y,min(32,round(min(w,h)*23),round(max(w,h)*39/len(ref))),90 if h>w*1.28 else 0)
    for args in [('G   +5V',10,6.85),('SWD',2.25,10.75),('CAN',4.8,16.2),('TERM',6.3,21.9),
                 ('I2C',13,26.7),('RESET',26,43.65),('USER',35,43.65),('ADC',43.7,39.6),
                 ('3V3  A   B   G',45.7,40.65,23),('UART',55.3,32.6,28,90),('SPI',55.6,12.8,26,90),
                 ('SHT',52,9.4,24),('IMU',40.8,27.5,25),('EXT',14,1.3,23),
                 ('X1',53.7,29.8,32),('RUN',51.6,41.3,23),('ERR',51.6,36,23),('SD',33,5.6,27),('FS',26,13.8,22)]:
        if REV_B and args[0]=='G   +5V':args=('G   +5V',10,.52,22)
        label(3,*args)
    if REV_C:
        label(3,'3V3',3,8.35,24,90)
        label(3,'PWR',14.8,6.6,23)
    for y in (37.5,39.5):box(3,51.6,y,.16,1.28)
    for r,keys in {'J2':'5V G','J4':'3V A B G','J5':'H L G','J6':'3V TX RX G','J7':'3V SCL SDA G','J8':'3V CS CK MI MO G','J9':'3V IO CK SO R G'}.items():
        for i,key in enumerate(keys.split(),1):
            l,t,rr,b=bounds[r][next(j for j,p in enumerate(load(OUT/'board.json')[r]['pads']) if p[0]==str(i))]
            x,y=(l+rr)/2,(t+b)/2
            dx,dy={'J5':(2.1,0),'J6':(-2.1,0),'J8':(-2.1,0),'J4':(0,-2.1),'J9':(0,-2.1)}.get(r,(0,2.1))
            label(4,key,x+dx,y+dy,25)
    for args in [('BANYU   /   X1',30,20,76),('ROBOT DATA LOGGER     REV A',30,23.6,39),
                 ('STM32F405    +    ICM-42688-P',30,25.8,32),('USB FS',26,9,34),('microSD',42,9,40),
                 ('SWD',10,9,32),('I2C',15,28.5,30),('SPI',53.4,12.5,31,90),('UART',53.4,32.5,31,90),('ADC',45.7,38.8,30),
                 ('CR1220',12,35,38),('RESET',26,39.7,30),('USER',35,39.7,30),('CAN',7.4,17.8,33)]:label(4,*args)
    payload=b'|\n'.join(rows)
    if REV_B:payload=payload.replace(b'REV A',b'REV B')
    if REV_B1:payload=payload.replace(b'REV B"',b'REV C"' if REV_C else b'REV B.1"')
    PCB.write_bytes(payload)

def validate():
    report={}
    for path in (SCH,PCB):
        rows=[];doc=None;canvas=None
        for line in path.read_bytes().splitlines():
            if not line:continue
            h,body=line.split(b'||',1);body=body.removesuffix(b'|');kind=json.loads(h)['type']
            if kind=='DOCHEAD':doc=json.loads(body)['docType']
            if doc=='FOOTPRINT' and kind=='META':title=json.loads(body)['title']
            if REV_B and doc=='FOOTPRINT' and kind=='POLY' and title=='BAT-SMD_CR1220-2':
                poly=json.loads(body)
                if poly['layerId']==3 and -285 in poly['path']:
                    poly['path']=[-226 if p==-285 else p for p in poly['path']]
                    body=json.dumps(poly,separators=(',',':')).encode()
            if REV_B and doc=='FOOTPRINT' and kind=='PAD' and title=='SENSORM-SMD_SHT40-AD1B':
                pad=json.loads(body)
                if pad['num']=='5':
                    pad['topPasteExpansion']=pad['bottomPasteExpansion']=-3937.0080000000003
                    pad['topSolderExpansion']=2
                    body=json.dumps(pad,separators=(',',':')).encode()
            if doc=='FOOTPRINT' and kind in ('POLY','FILL','STRING','LINE','ARC') and body and json.loads(body).get('layerId')==3:
                if title.startswith(('R0603','C0603','C0805','HDR-','IND-SMD','SD-SMD','LED0805','SW-SMD_JS','CRYSTAL-','USB-C_')):continue
            if body and doc in ('SCH_PAGE','PCB'):
                d=json.loads(body)
                if kind=='META' and doc=='SCH_PAGE':canvas=len(rows)+1
                if kind=='CANVAS':canvas=None
                if kind=='ATTR' and d.get('key')=='NO_CONNECT':
                    for k in ('keyVisible','valueVisible','rotation','color','fillColor','fontSize','fontWeight','fontFamily','underline','italic','align'):d.setdefault(k,None)
                if kind=='TEXT':d.setdefault('strikeout',False)
                if kind=='PREFERENCE':d.setdefault('preferenceConfig','')
                if kind=='PRIMITIVE':d.setdefault('display',True)
                if kind in ('ATTR','TEXT','PREFERENCE','PRIMITIVE'):body=json.dumps(d,ensure_ascii=False,separators=(',',':')).encode()
            rows.append(h+b'||'+body)
        if canvas:rows.insert(canvas,b'{"type":"CANVAS","ticket":5,"id":"CANVAS"}||{"originX":0,"originY":0,"yAxisDirection":"up"}')
        path.write_bytes(b'|\n'.join(rows)+b'|\n')
        result=cli.cli('format','validate','--file',path);report[path.name]=result['summary'];save(OUT/(path.name+'.format.json'),result)
    print(report)
if __name__=='__main__':art();validate()
