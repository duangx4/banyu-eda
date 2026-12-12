from conventions import NETS, marker

POS = {
    'J1':(130,190,180), 'R1':(245,250,270), 'R2':(315,250,270),
    'U1':(560,190,180), 'C1':(430,245,270), 'R3':(485,245,270), 'C2':(700,245,270),
    'J2':(855,195,0), 'SW1':(1030,170,0),
    'U2':(340,565,0), 'C3':(190,640,270), 'C4':(460,650,270), 'C5':(470,505,270),
    'R4':(320,455,0), 'R5':(715,575,0), 'R6':(770,650,270), 'C6':(835,650,270),
    'U3':(960,565,0), 'C7':(1035,510,270), 'D1':(1070,573,180), 'R7':(1130,650,270)
}
POS = {r:(x,y,90 if a==270 else a) for r,(x,y,a) in POS.items()}
POS.update(C4=(120,640,90),C5=(470,490,90),R4=(340,475,180),C7=(1035,510,90))


def drawing():
    wires, signs = [], []
    def wire(key,*xy):
        pts=list(zip(xy[::2],xy[1::2],strict=True))
        if any(x!=u and y!=v for (x,y),(u,v) in zip(pts,pts[1:])):
            raise ValueError(xy)
        wires.append([NETS[key].name, list(xy)])
    def mark(key,x,y,direction=None):
        signs.append(marker(key,x,y,direction=direction))
    def rail(key,*xy):
        wire(key,*xy)
        mark(key,*xy[-2:])
    def ground(*xy):
        rail('GND',*xy)
    wire('GND',90,170,65,170,65,220,90,220)
    ground(65,220,65,300)
    wire('GND',180,170,200,170,200,220,180,220)
    ground(200,220,200,300)
    wire('VBUS',180,180,220,180,220,210,180,210)
    rail('VBUS',220,180,220,125)
    wire('CC1',180,200,245,200,245,230)
    wire('CC2',180,190,315,190,315,230)
    mark('CC1',233,200); mark('CC2',275,190)
    for x in (245,315): ground(x,270,x,300)
    rail('VBUS',515,180,430,180,430,125)
    wire('VBUS',430,180,430,225)
    wire('PROG',515,200,485,200,485,225)
    mark('PROG',494,200)
    rail('CHG_BAT',605,180,700,180,700,125)
    wire('CHG_BAT',700,180,700,225)
    ground(605,190,650,190,650,300)
    for x in (430,485,700): ground(x,265,x,300)
    rail('BAT',880,185,920,185,920,125)
    ground(880,205,920,205,920,300)
    rail('CHG_BAT',1020,185,1020,215,980,215,980,125)
    rail('VLED',1040,185,1040,215,1120,215,1120,125)
    rail('BAT',1030,185,1030,275,1080,275,1080,250)
    # Timer: direct feedback path between output, R4, C3 and both comparator inputs.
    wire('TIM',320,475,190,475,190,570,290,570)
    wire('TIM',190,570,190,620)
    wire('TIM',390,560,410,560,410,435,190,435,190,475)
    mark('TIM',245,475)
    wire('CLK',360,475,435,475,435,570,390,570)
    wire('CLK',435,570,465,570)
    mark('CLK',465,570,'OUT')
    rail('VLED',290,550,255,550,255,510)
    rail('VLED',390,580,455,580,455,620,510,620,510,605)
    ground(390,550,395,550,395,690)
    wire('CTRL',290,580,120,580,120,625)
    mark('CTRL',130,580)
    ground(120,655,120,700);ground(190,660,190,700)
    rail('VLED',470,470,470,435);ground(470,510,470,530)
    wire('CLK',680,575,695,575);mark('CLK',680,575,'IN')
    wire('ENV',735,575,920,575)
    mark('ENV',802,575)
    for x in (770,835):
        wire('ENV',x,575,x,630);ground(x,670,x,700)
    rail('VLED',960,525,960,455)
    wire('VLED',960,470,1035,470,1035,490)
    ground(1035,530,1035,540)
    ground(960,605,960,700)
    wire('LED_A',1000,565,1050,565);mark('LED_A',1002,565)
    wire('SENSE',1090,565,1130,565,1130,630)
    wire('SENSE',920,555,895,555,895,425,1130,425,1130,565)
    mark('SENSE',1010,425);ground(1130,670,1130,700)
    return dict(wires=wires,signs=signs,panels=[
        [30,55,340,300,'01   USB-C 输入'],[385,55,375,300,'02   锂电池充电'],
        [775,55,430,300,'03   电池与模式切换'],[30,370,550,380,'04   555 定时与反馈'],
        [595,370,610,380,'05   亮度包络与 LED 恒流驱动']])


def typography(path):
    import json
    lines=path.read_bytes().splitlines(keepends=True)
    parents={}
    for line in lines:
        if b'"key":"Designator"' in line:
            d=json.loads(line.rstrip(b'\r\n').removesuffix(b'|').split(b'||',1)[1])
            parents[d['parentId']]=d['value']
    labels={s['name']:s for s in drawing()['signs'] if s['kind']=='label'}
    page=False
    for i,line in enumerate(lines):
        if not line.strip(): continue
        header,raw=line.rstrip(b'\r\n').removesuffix(b'|').split(b'||',1)
        kind=json.loads(header)['type']
        if not raw: continue
        a=json.loads(raw)
        if kind=='DOCHEAD': page=a['docType']=='SCH_PAGE'
        if not page or kind!='ATTR': continue
        key,value=a['key'],a.get('value')
        if key=='NET' and value in labels:
            s=labels[value]
            a.update(x=s['x'],y=-s['y']+1,rotation=0,align='CENTER_BOTTOM',fontSize=7)
        elif key=='Name' and value=='555_OUT':
            a.update(valueVisible=True,fontSize=7)
        elif key=='Name' and parents.get(a['parentId'])=='D1':
            a.update(x=1070,y=-600,align='CENTER_MIDDLE')
        elif key=='Name' and parents.get(a['parentId'])=='R7':
            a.update(x=1140,y=-659,align='LEFT_MIDDLE')
        elif key=='Name' and parents.get(a['parentId'])=='U3':
            a.update(x=945,y=-630,align='RIGHT_MIDDLE')
        else: continue
        lines[i]=header+b'||'+json.dumps(a,ensure_ascii=False,separators=(',',':')).encode()+b'|'+line[len(line.rstrip(b'\r\n')):]
    path.write_bytes(b''.join(lines))
