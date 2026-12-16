'''Local interface contract for the STM32 full breakout pilot. Units are V, mA, mW and mm.'''
from math import isfinite
import re

from .assembly import LIB, check_request, compose
from .design import analyze, breakout_rows, connections, require


# Choices are explicit answers, never defaults. Numbers are maxima except input capacity.
QUESTIONS = {
    'mcu': '要沿用哪一款主控？请核对完整型号。',
    'vin': '现有直流电源的标称电压是多少伏？',
    'supplyMa': '电源能给这块板持续提供多少毫安？',
    'outputs': '要引出哪几路电源？是否要分别用灯显示供电状态？',
    'load5Ma': '5 V 外设合计最多用多少毫安？没有外设填 0。',
    'load33Ma': '3.3 V 外设合计最多用多少毫安？不含主控和指示灯。',
    'mcuMa': '主控预留多少毫安？',
    'buckMw': '给 5 V 降压模块留了多少毫瓦的散热预算？',
    'ldoMw': '给 3.3 V 稳压器留了多少毫瓦的散热预算？',
    'headers': '是否将全部 48 个物理脚引出并标丝印，VBAT 与板上 3.3 V 共网？',
    'harness': '电源线的插头型号和插拔方向是什么？',
    'pin1': '按板端脚号，电源线正极接 1 脚还是 2 脚？',
    'side': '从元件面看，电源入口放在左侧还是右侧？',
    'widthMm': '允许的最大板宽是多少毫米？',
    'heightMm': '允许的最大板长是多少毫米？',
    'plugMm': '从板面到插头插拔所需的总高度是多少毫米？含操作余量。',
    'freeMm': '插头上方从板面到外壳有多少毫米净空？',
}
CHOICES = dict(mcu=['STM32F103C8T6'], vin=[12], outputs=['5+3.3-led'], headers=['all48-vbat33'],
               harness=['PHR-2-top'], pin1=['positive','ground'], side=['left','right'])
LIMITS = ('仅核对板框和给定的垂直插拔高度，未验证外壳、线束弯折、安装孔及实物配合。',
          '功耗是标称估算，未计静态电流、启动瞬态、温升及降额。未设计反接、浪涌或热插拔保护。',
          '主控使用内部时钟。VBAT 共用 3.3 V，不能单独接电池。')


def issues(facts, request):
    require(isinstance(facts,dict) and facts.keys() <= QUESTIONS.keys(), '存在未知的答复字段')
    missing = []
    conflicts = {}
    for key,question in QUESTIONS.items():
        if key not in facts:
            missing.append(dict(field=key,question=question,choices=CHOICES.get(key)))
            continue
        value = facts[key]
        if key in CHOICES:
            if value not in CHOICES[key] or isinstance(value,bool):
                conflicts[key] = '该试用模块仅支持 '+ ' / '.join(map(str,CHOICES[key]))
        elif not (type(value) in (float,int) and 0 <= value <= 100000 and isfinite(value) and
                  (value>0 or key in ('load5Ma','load33Ma'))):
            conflicts[key] = '请提供有效数值，只有外设负载允许为零'
    if facts.get('pin1')=='ground':
        conflicts['pin1'] = '线束极性相反。板端 J1.1 必须接正极，J1.2 接地。'
    if {'plugMm','freeMm'} <= facts.keys() and not {'plugMm','freeMm'} & conflicts.keys():
        if facts['plugMm']>facts['freeMm']:
            conflicts['freeMm'] = '外壳净空不足，插头无法垂直插拔'
    for key,minimum in [('widthMm',76),('heightMm',48)]:
        if key in facts and key not in conflicts and facts[key]<minimum:
            conflicts[key] = f'当前全引出模块至少需要 {minimum} mm'
    text = request.upper()
    parts = set(re.findall(r'STM32[A-Z]\d{3}[A-Z0-9]*',text))
    volts = {float(v) for v in re.findall(r'(\d+(?:\.\d+)?)\s*(?:V|伏)',text)}
    # Input and output rails share the same units. Only explicit input phrases bind the source.
    compact = re.sub(r'\s+','',text)
    voltage = r'(?<![\d.])(\d+(?:\.\d+)?)(?:V|伏)'
    inputs = re.findall(voltage+r'(?:直流|DC)?(?:电源)?(?:输入|直供)',compact)
    inputs += re.findall(r'(?:输入(?:电源|电压)?|VIN)(?:为|是|[:：=])?(?:直流|DC)?'+voltage,compact)
    if any(float(value)!=12 for value in inputs):
        conflicts['request'] = '题面明确指定了其他输入电压。当前模块仅支持 12 V 输入，5 V 和 3.3 V 为输出。'
    elif (any(not 'STM32F103C8T6'.startswith(part) for part in parts) or volts-{12,5,3.3} or
            re.search(r'不要主控|无需主控|不需要主控|升压|另接电池|外接电池|不[用要]指示灯',text)):
        conflicts['request'] = '题面与当前 12 V 输入、STM32F103C8T6 全引出双灯样板不兼容'
    if not missing and not conflicts:
        try:
            budget(facts)
        except ValueError as error:
            conflicts['power'] = str(error)
    return missing,conflicts


def budget(facts):
    # Lower bound uses the smallest LED load the registered modules can produce.
    regs = LIB['regulators']
    buck,ldo = regs['K7805-500R3'],regs['AP2112K-3.3']
    i33 = facts['mcuMa']+facts['load33Ma']+.13
    i5 = facts['load5Ma']+i33+.3
    require(i33<=ldo['capacity'] and i5<=buck['capacity'],'外设和主控合计超过稳压级电流预算')
    require(i5*5/(12*buck['efficiency'])<=facts['supplyMa'],'输入供电电流不足')
    losses(facts, i5*5*(1/buck['efficiency']-1), i33*1.7)


def losses(facts,buck,ldo):
    require(buck<=facts['buckMw'],'5 V 降压模块损耗超出散热预算')
    require(ldo<=facts['ldoMw'],'3.3 V 稳压器损耗超出散热预算')


def brief(facts):
    # Only validated design inputs are public. No raw request, sources, task id or host paths.
    side = {'left':'左','right':'右'}[facts['side']]
    return (f"设计 {facts['mcu']} 主控板，12V 直流输入转 5V 和 3.3V，分别用 LED 指示，"
            f"两路都引出低压电源排针。全部物理脚引出排针并标丝印，VBAT 并 3.3V。"
            f"从元件面看输入在{side}侧，板宽不超过 {facts['widthMm']} mm，板长不超过 {facts['heightMm']} mm。"
            f"5V 和 3.3V 外设分别为 {facts['load5Ma']} 和 {facts['load33Ma']} mA，主控 {facts['mcuMa']} mA。"
            f"电源可提供 {facts['supplyMa']} mA。降压模块和线性稳压器散热预算分别为 {facts['buckMw']} 和 {facts['ldoMw']} mW。")


def design(plan,facts):
    data = compose(plan)
    check_request(brief(facts),data)
    require(plan['layout']['side']==facts['side'],'输入侧与答复不符')
    width,height = data['size']
    require(width<=facts['widthMm'] and height<=facts['heightMm'],'板框超过安装空间，请缩小布局')
    pins = connections(data)
    require(pins['J1']=={'1':'V12','2':'GND'} and data['parts']['J1'][0]=='ph2' and
            pins.get('J2')=={'1':'V5','2':'GND','3':'V33'},'请引出两路低压电源并核对正负极')
    require(len(breakout_rows(data))==48 and len(data['led'])==2,'需要 48 脚排针和双路电源指示')
    rails = data['rails']
    rails['V12'][1] = min(rails['V12'][1],facts['supplyMa'])
    rails['V5'][2] = facts['load5Ma']
    rails['V33'][2] = facts['load33Ma']+facts['mcuMa']
    actual = analyze(data)['rails']
    losses(facts,actual['V5']['lossMw'],actual['V33']['lossMw'])
    return data


def interface(data,facts):
    pins = connections(data)
    return dict(view='元件面俯视，板框左上角为原点，向右为 X 正向、向下为 Y 正向，单位 mm。按板端脚号配对。',
                sizeMm=data['size'], harness=facts['harness'], plugMarginMm=round(facts['freeMm']-facts['plugMm'],4),
                connectors={ref:dict(part=data['devices'][p[0]][1],xyMm=p[2:4],angle=p[4],pins=pins[ref])
                            for ref,p in data['parts'].items() if ref.startswith('J')},
                power=analyze(data),pinout=breakout_rows(data),risks=list(LIMITS))


def check_scope(data,approved,facts):
    from .wish import digest
    original = design(approved['plan'],facts)
    require(digest(original)==approved['designSha256'],'已确认方案无法复算')
    fixed = {key:value for key,value in data.items() if key not in ('priority','groundLinks')}
    require(digest(dict(fixed,priority=original['priority']))==approved['designSha256'],
            '工程变更超出已确认范围')
    require(interface(data,facts)==approved['interface'],'接口表与确认版不一致')
