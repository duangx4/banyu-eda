'''Compile selected power stages, indicators and processor cells to a BoardKit design.'''
from collections import Counter
from pathlib import Path
import re
import tomllib

from .design import analyze, breakout_rows, require, sheet, validate

with Path(__file__).with_name('library.toml').open('rb') as stream:
    LIB = tomllib.load(stream)


def rail(v):
    return {12:'V12', 5:'V5', 3.3:'V33'}[v]


def supply_chain(supply):
    vin = supply['vin']
    require(type(vin) in (float,int) and vin in (3.3,5,12), '输入支持 3.3、5 或 12 V')
    require(type(supply['output']) is bool, 'output 应为布尔值')
    chain = []
    for name in supply['stages'].split():
        part = LIB['regulators'].get(name)
        require(part and part['input']==vin, '稳压器与上级输出不符，请按输入至输出的顺序选型')
        chain.append(part)
        vin = part['output']
    return chain


def rotate(x,y,angle):
    for _ in range((angle%360)//90):
        x,y = y,-x
    return x,y


class Assembly:
    def __init__(self, width, height):
        self.count = Counter()
        self.data = dict(name='BanyuWish',title='BANYU    /    ENGINEERING SAMPLE',size=[width,height],
                         ground='GND',clearance=.185,priority=[],widths={'GND':.24},parts={},sections={},
                         devices={},manufacturers={},datasheets={},pinNames={},led={},rails={},limits={},
                         legends=[],refs={})

    def place(self, section, prefix, device, nets, x,y, angle=0, label=None):
        self.count[prefix] += 1
        ref = prefix+str(self.count[prefix])
        data = self.data
        for key in ('devices','manufacturers','datasheets'):
            if device in LIB[key]:
                data[key][device] = LIB[key][device]
        if device in LIB['pins']:
            data['pinNames'][ref] = {str(i):p for i,p in enumerate(LIB['pins'][device].split(),1)}
        data['parts'][ref] = [device,' '.join(nets),round(x,4),round(y,4),angle%360]
        data['sections'].setdefault(section,[]).append(ref)
        if label:
            data['refs'][ref] = [round(x+label[0],4),round(y+label[1],4)]
        return ref

    def power(self, x,y, supply, chain, volts, ohms):
        data, vin = self.data, supply['vin']
        legends, rails = data['legends'], data['rails']
        data['widths'][rail(vin)] = .5 if vin==12 else .32
        rails[rail(vin)] = [vin,500,0]
        inlet = self.place('DC INPUT','J','ph2',[rail(vin),'GND'],x+5,y+7,0,(0,4))
        legends.append([f'{vin:g}V IN',x+5,y+1.6,33])
        data['terminalMarks'] = [[inlet,'1',rail(vin),'+',x+6,y+3.4], [inlet,'2','GND','-',x+4,y+3.4]]
        cursor = y+8
        if not chain:
            self.place('DC INPUT','C','1u',[rail(vin),'GND'],x+13,cursor,270,(2,0))
            cursor += 8
        for reg in chain:
            device, vout = reg['device'], reg['output']
            section = f'{vout:g} V REGULATOR'
            nets = {'VIN':rail(vin),'GND':'GND','EN':rail(vin),'NC':'-','+VO':rail(vout),'VOUT':rail(vout)}
            pins = [nets[n] for n in LIB['pins'][device].split()]
            large = device=='buck'
            cx = x+18
            # At 180 degrees the K78 input faces the inlet and its body extends above the pin row.
            u = self.place(section,'U',device,pins,cx,cursor,180 if large else 0,(0,-6.7 if large else -2.7))
            data['limits'][u+'.1'] = reg['range']
            rails[rail(vout)] = [vout,reg['capacity'],0,rail(vin),reg['efficiency']]
            data['widths'][rail(vout)] = .4 if vout==5 else .24
            for side,cap,net in zip((-1,1),reg['caps'],(rail(vin),rail(vout))):
                offset = (4.13 if side<0 else 3.54) if large else 4
                self.place(section,'C',cap,[net,'GND'],cx+side*offset,cursor+(5.4 if large else 0),
                           0 if side==1 else 180,(0,1.8))
            vin = vout
            cursor += 14 if large else 7
        outputs = [n for n,r in rails.items() if r[0] <= 5]
        if supply['output']:
            require(outputs, '请先定义低压输出')
            out = [outputs[0],'GND',outputs[-1]]
            header = self.place('DC OUTPUT','J','hdr3',out,x+5,cursor,270,(-2.5,0))
            for i,n in enumerate(out):
                mark = f'{rails[n][0]:g}V' if n in rails else 'GND'
                data['terminalMarks'].append([header,str(i+1),n,mark,x+8.7,cursor+(i-1)*2.54])
            for n in outputs:
                rails[n][2] += 50
        for i,v in enumerate(volts):
            yy = cursor+i*5
            signal = 'LED'+rail(v)[1:]
            r = self.place('INDICATORS','R',str(ohms),[rail(v),signal],x+14,yy,0,(0,-1.6))
            d = self.place('INDICATORS','D','led',[signal,'GND'],x+20,yy,180,(0,-1.8))
            legends.append([f'{v:g}V',x+24.5,yy,32])
            data['led'][r] = [d,ohms,2.0]
        data['priority'] = list(rails)

    def processor(self, spec, mode, cx,cy,turn,pitch):
        data, device = self.data,spec['device']
        names = LIB['pins'][device].split()
        power = rail(spec['vdd'])
        data['rails'][power][2] += 100
        active = set(spec['debug']+spec['pullDown']+[spec['reset']])
        pins = [power if p in spec['positive'] else 'GND' if p in spec['negative'] else
                p.split('-')[0] if mode=='all' or p in active else '-' for p in names]
        u = self.place('PROCESSOR','U',device,pins,cx,cy,turn,(0,0))
        data['silkInset'] = {data['devices'][device][2]:spec['silkInset']}
        for i,name in enumerate(names,1):
            if name in spec['positive']:
                data['limits'][f'{u}.{i}'] = spec['range']

        def relative(section,prefix,part,nets,x,y,a,offset):
            dx,dy = rotate(x,y,turn)
            return self.place(section,prefix,part,nets,cx+dx,cy+dy,a+turn,rotate(*offset,turn))

        # Locate local bypass capacitors and straps from the package pin sequence.
        count = len(pins)//4
        require(count*4==len(pins), '引出目前只支持四边等脚数的封装')
        for name in spec['positive']+spec['pullDown']:
            edge, index = divmod(names.index(name),count)
            a = 90*(edge+spec['pinOneSide'])
            t = (index-(count-1)/2)*.5
            pull = name in spec['pullDown']
            part = '10000' if pull else '4u7' if name=='VBAT' else '10n' if name=='VDDA' else '100n'
            xy = rotate(t,7,a)
            relative('STARTUP' if pull else 'DECOUPLING','R' if pull else 'C',part,
                     [name if pull else power,'GND'],*xy,a+270,rotate(0,2.3,a))
            if name=='VDDA':
                relative('DECOUPLING','C','1u',[power,'GND'],*rotate(t+2,7,a),a+270,rotate(.35,2.3,a))
        reset = spec['reset']
        relative('RESET','R','10000',[power,reset],-1,10.8,0,(-1.3,1.5))
        relative('RESET','C','100n',[reset,'GND'],2.6,10.8,0,(.7,1.5))
        relative('RESET','SW','button',[reset,reset,'GND','GND'],-9,9,0,(0,-4.3))
        data['legends'].append(['RESET',*[a+b for a,b in zip((cx,cy),rotate(-9,13.5,turn))],28])
        if mode=='all':
            headers = {}
            for edge in range(4):
                angle = (turn+90*(edge+spec['pinOneSide']))%360
                dx,dy = rotate(0,pitch,angle)
                start = edge*count
                header = self.place(f'PINS {start+1} - {start+count}','J','hdr'+str(count),
                                    pins[start:start+count],cx+dx,cy+dy,angle,rotate(0,-2.4,angle))
                headers[header] = [start+1,2.54,3.4 if dx+dy>0 else -3.4,28]
            data['breakouts'] = {u:headers}
        else:
            self.place('DEBUG','J','hdr5',[power,*spec['debug'],'GND'],cx+18,cy,270,(-2.5,0))
            for i,name in enumerate(['3V3','CLK','DIO','RST','GND']):
                data['legends'].append([name,cx+21.5,cy+(i-2)*2.54,27])


def compose(plan):
    supply,layout = plan['supply'],plan['layout']
    chain = supply_chain(supply)
    available = [supply['vin']]+[stage['output'] for stage in chain]
    lights = plan.get('indicators',{})
    volts = [float(s) for s in lights.get('volts','').split()]
    ohms = lights.get('ohms',1000)
    require(not lights or (volts and len(set(volts))==len(volts) and set(volts) <= set(available)&{3.3,5}
            and type(ohms) is int and ohms in (1000,10000)), '指示电压应为已有 5 或 3.3 V，限流为 1000 或 10000 欧')
    control = plan.get('controller')
    require(control or lights or supply['output'], '需要主控、指示灯或输出接口')
    side,turn,pitch,margin = (layout[k] for k in ('side','turn','pitch','margin'))
    require(side in ('left','right') and type(turn) is int and turn in (0,90,180,270) and
            all(type(v) in (int,float) for v in (pitch,margin)) and 18 <= pitch <= 24 and 0 <= margin <= 5,
            '布局参数超出范围')
    radius = pitch+6 if control else 0
    rows = 8+(sum(14 if stage['device']=='buck' else 7 for stage in chain) or 8)
    strip = 28
    w = strip+2*(radius+margin)
    h = max(2*radius,rows+max(12,6*len(volts)))+2*margin
    board = Assembly(w,h)
    x = margin if side=='left' else w-strip-margin
    board.power(x,margin+(h-2*margin-rows-12)/2,supply,chain,volts,ohms)
    if control:
        spec = LIB['processors'].get(control['part'])
        require(spec and spec['vdd'] in available and control['pins'] in ('all','swd'), '主控、供电或引出模式不支持')
        board.processor(spec,control['pins'],w-margin-radius if side=='left' else margin+radius,h/2,turn,pitch)
        board.data['legends'].extend([['VBAT = 3V3',x+14,h-margin-4,30],['BANYU   /   '+control['part'],x+14,h-margin-2,32]])
    data = board.data
    validate(data)
    analyze(data)
    sheet(data)
    return data


def check_request(request,data):
    '''Independent checks for explicit numeric requirements and fully labelled breakout requests.'''
    text = re.sub(r'\s+','',request.upper())
    expected = [float(v) for v in re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*(?:V|伏)',request.upper())]
    actual = [r[0] for r in data['rails'].values()]
    require(expected and set(expected)<=set(actual) and max(expected)==actual[0], '题面电压不足或供电不匹配')
    if re.search(r'(?:3\.3|5)V(?:升压|转)12V',text):
        raise ValueError('工具库没有对应升压级')
    if re.search(r'(?:无需|不用|不要|不需要|不带|不加|无)主控',text):
        require(not any(p['device'] in data['devices'] for p in LIB['processors'].values()),'题面不需要主控')
    elif 'STM32' in text or '主控' in text:
        require(any(part in text or (part=='STM32F103C8T6' and 'STM32C8T6' in text)
                    for part,spec in LIB['processors'].items() if spec['device'] in data['devices']),
                '题面主控型号不明确或不符')
    if re.search(r'全(?:部)?(?:物理)?(?:针脚|引脚|管脚|脚)|所有(?:的)?(?:针脚|引脚|管脚|脚)',text):
        require(breakout_rows(data), '应逐个物理脚引出并标注丝印')
    if re.search(r'LED|指示灯',text):
        require(data['led'], '没有指示电路')
        if len(expected)>=3 and not re.search('仅|只|单路',text):
            require(set(actual[1:])=={data['rails'][data['parts'][ref][1].split()[0]][0] for ref in data['led']},
                    '各路输出应分别指示')
