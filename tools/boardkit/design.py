'''Portable design contract. Distances in mm, voltages in V, currents in mA.'''
from collections import Counter
from copy import deepcopy
import math
import re
import tomllib


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_design(path):
    with path.open('rb') as f:
        data = tomllib.load(f)
    validate(data)
    return data


def connections(data):
    nets = {}
    for ref, (_, pins, *_) in data['parts'].items():
        if isinstance(pins, str):
            pins = {str(i): n for i, n in enumerate(pins.split(), 1)}
        require(pins and all(re.fullmatch(r'[a-zA-Z0-9_.+-]+', k) and re.fullmatch(r'[a-zA-Z0-9_+.-]+', n)
                             for k, n in pins.items()), '引脚或网络名无效 '+ref)
        nets[ref] = {k: '' if n == '-' else n for k, n in pins.items()}
    counts = Counter(net for pins in nets.values() for net in pins.values() if net)
    require(counts[data['ground']] >= 2, '缺少地网')
    single = [k for k, v in counts.items() if v < 2]
    require(not single, '单端悬空网络 '+','.join(single))
    return nets


def breakout_rows(data, nets=None):
    '''Map a numbered package onto centred single-row headers in top-view mm.'''
    nets = connections(data) if nets is None else nets
    rows, used = [], set()
    for source, headers in data.get('breakouts', {}).items():
        names = data.get('pinNames', {}).get(source, {})
        require(source in nets and names.keys() == nets[source].keys(), '全引出需完整的引脚名称 '+source)
        covered, labels = set(), set()
        for ref, (first,pitch,offset,size) in headers.items():
            require(ref in nets and ref not in used and ref not in data['breakouts'], '无效或重复排针 '+ref)
            used.add(ref)
            x,y,angle = data['parts'][ref][2:]
            dx,dy = {0:(1,0),90:(0,-1),180:(-1,0),270:(0,1)}[angle]
            count = len(nets[ref])
            require(type(first) is int and 0 < pitch <= 10 and abs(offset) > pitch/2 and 0 < size*.0254 < pitch,
                    '排针参数无效 '+ref)
            for pos in range(1,count+1):
                pin, slot = str(first+pos-1), str(pos)
                require(pin in names and pin not in covered and slot in nets[ref], '重复或无效脚号 '+source+'.'+pin)
                net = nets[source][pin]
                require(net and net == nets[ref][slot],f'引出网络不符 {source}.{pin} -> {ref}.{slot}')
                label = names[pin].partition('-')[0].replace('_','')
                require(re.fullmatch('[A-Za-z0-9]+',label) and label not in labels,'丝印名称缺失或冲突 '+label)
                labels.add(label)
                covered.add(pin)
                d = (pos-(count+1)/2)*pitch
                px,py = round(x+dx*d,5),round(y+dy*d,5)
                tx,ty = round(px+abs(dy)*offset,5),round(py+abs(dx)*offset,5)
                require(0 < tx < data['size'][0] and 0 < ty < data['size'][1], '排针丝印越界 '+ref)
                rows.append(dict(source=source,pin=pin,name=names[pin],header=ref,slot=slot,net=net,label=label,
                                 xMm=px,yMm=py,textXmm=tx,textYmm=ty,sizeMil=size,angle=90 if dx else 0))
        require(covered == names.keys(), '引出未覆盖所有引脚 '+source)
    return sorted(rows,key=lambda r:(r['source'],int(r['pin'])))


def validate(data):
    require(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,47}', data['name']), '无效工程名')
    w, h = data['size']
    require(5 <= w <= 160 and 5 <= h <= 160, '板框超出当前路由范围')
    for x, y, a, b in data.get('keepouts', []):
        require(0 <= x < x+a <= w and 0 <= y < y+b <= h, '禁布区越界')
    refs = [ref for group in data['sections'].values() for ref in group]
    require(len(refs) == len(set(refs)) and set(refs) == data['parts'].keys(), '原理图分区缺件或重复')
    for ref, (device, pins, x, y, angle) in data['parts'].items():
        require(re.fullmatch(r'[A-Z][A-Z0-9_]*\d[A-Z]?', ref), '无效位号 '+ref)
        code, mpn, footprint, label, *query = data['devices'][device]
        require(re.fullmatch('C[0-9]+', code) and all((mpn, footprint, label)) and len(query) <= 1, '料号不完整 '+ref)
        require(0 < x < w and 0 < y < h and angle in (0,90,180,270), '位置或角度无效 '+ref)
    nets = connections(data)
    signals = {n for row in nets.values() for n in row.values() if n}
    for name, width in data.get('widths', {}).items():
        require(name in signals and .15 <= width <= 2, '网络或线宽无效 '+name)
    require(set(data.get('priority', [])) <= signals, '关键网络不存在')
    require(set(data.get('rails', {})) <= signals, '供电网络不存在')
    require(data['ground'] not in data.get('rails', {}), '地网不能同时作为正电源')
    for key in ('pinNames','refs','led'):
        require(set(data.get(key,{})) <= nets.keys(), '位号已失效 '+key)
    for ref, names in data.get('pinNames',{}).items():
        require(names.keys() <= nets[ref].keys(), '引脚功能声明已失效 '+ref)
    breakout_rows(data,nets)
    for ref, (led, ohms, _) in data.get('led',{}).items():
        label = data['devices'][data['parts'][ref][0]][3]
        require(led in nets and resistance(label) == ohms, 'LED 或限流电阻标称值不符 '+ref)


def revise(data, changes):
    '''Apply a complete batch to a new design. A partial or invalid batch never reaches the editor.'''
    result = deepcopy(data)
    for change in changes:
        if change['op'] == 'width':
            result.setdefault('widths',{})[change['net']] = change['mm']
            continue
        op, ref = change['op'], change['ref']
        parts = result['parts']
        require((op == 'add') == (ref not in parts), '位号与操作不符 '+ref)
        if op == 'add':
            parts[ref] = change['part']
            result['sections'][change['section']].append(ref)
        elif op == 'remove':
            del parts[ref]
            for group in result['sections'].values():
                if ref in group:
                    group.remove(ref)
            result.get('refs', {}).pop(ref, None)
        elif op == 'replace':
            parts[ref][0] = change['device']
            if ref in result.get('led',{}):
                value = resistance(result['devices'][change['device']][3])
                require(change.get('ohms',value) == value, '限流电阻与替代料标称值不符 '+ref)
                result['led'][ref][1] = value
        elif op == 'wire':
            parts[ref][1] = change['pins']
        elif op == 'place':
            parts[ref][2:] = change['at']
        else:
            raise ValueError('未知变更 '+op)
    validate(result)
    analyze(result)
    return result


def sheet(data):
    catalog, panels = {}, []
    groups = data['sections']
    columns = min(3, math.ceil(math.sqrt(len(groups))))
    nets = connections(data)
    for index, (title, refs) in enumerate(groups.items()):
        x, y = (index % columns)*810+30, (index//columns)*530+65
        panels.append([x,y,790,510,title])
        cols = min(3, math.ceil(math.sqrt(len(refs)))) if refs else 1
        rows = math.ceil(len(refs)/cols)
        require(len(refs) <= 9, '每区最多 9 件')
        for i, ref in enumerate(refs):
            require(len(nets[ref]) <= 8 or len(refs) == 1, '多脚器件需要独立分区 '+ref)
            code, mpn, footprint, label, *query = data['devices'][data['parts'][ref][0]]
            maker = data.get('manufacturers',{}).get(data['parts'][ref][0])
            catalog[ref] = dict(code=code, mpn=mpn, footprint=footprint, label=label, maker=maker, query=query[0] if query else code,
                                x=x+round((i%cols+.5)*790/cols), y=y+45+round((i//cols+.5)*465/rows))
    return dict(catalog=catalog, expected=nets, panels=panels, title=data['title'])


def check_devices(spec, actual):
    require(spec['expected'].keys() == actual['parts'].keys() == actual['picks'].keys(), '器件集合不符')
    for ref, expected in spec['expected'].items():
        part, target = actual['parts'][ref], spec['catalog'][ref]
        require(actual['picks'][ref][:3] == [target[k] for k in ('code','mpn','footprint')]
                and part['mpn'] == target['mpn'], '器件或封装不符 '+ref)
        numbers = [str(p[0]) for p in part['pins']]
        require(len(numbers) == len(set(numbers)) and set(numbers) == expected.keys(),
                f'实际引脚不符 {ref} {numbers}')


def resistance(label):
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([kKM]?)(?:Ω|ohm|R)?', label.strip())
    require(match, '无法核实限流电阻阻值 '+label)
    return float(match[1]) * {'':1, 'k':1000, 'K':1000, 'M':1000000}[match[2]]


def led_current(voltage, forward, resistance):
    require(all(math.isfinite(v) for v in (voltage, forward, resistance)) and 0 < forward < voltage and resistance > 0,
            'LED 电压或电阻无效')
    current = (voltage-forward)/resistance
    return dict(currentMa=round(current*1000, 5), resistorMw=round(current*current*resistance*1000, 5))


def analyze(data):
    rails, pins = data.get('rails', {}), connections(data)
    loads, result, leds = {}, {}, {}
    for key, (v, cap, load, *parent) in rails.items():
        require(all(math.isfinite(n) for n in (v,cap,load)) and v > 0 and cap > 0 and load >= 0, '电源参数无效 '+key)
        if parent:
            source, ratio = parent
            require(source in rails and rails[source][0] > v and 0 < ratio <= 1, '降压输入或效率无效 '+key)
        loads[key] = load
    for pin, (lo, hi) in data.get('limits', {}).items():
        ref, n = pin.split('.')
        rail = pins[ref][n]
        require(rail in rails and lo <= rails[rail][0] <= hi, '引脚电压不兼容 '+pin)
    for ref, (led, ohm, vf) in data.get('led', {}).items():
        rail, signal = pins[ref]['1'], pins[ref]['2']
        require(rail in rails and signal and pins[led] == {'1':signal, '2':data['ground']}, 'LED 连接不符 '+ref)
        leds[ref] = led_current(rails[rail][0], vf, ohm)
        loads[rail] += leds[ref]['currentMa']
    for key in sorted(rails, key=lambda k:rails[k][0]):
        v, capacity, _, *parent = rails[key]
        ma = loads[key]
        require(ma <= capacity, '电流预算超限 '+key)
        result[key] = dict(loadMa=round(ma,3), marginMa=round(capacity-ma,3), powerMw=round(v*ma,3))
        if parent:
            source, efficiency = parent
            vin = rails[source][0]
            # The contract uses 1 for a linear stage with equal input/output current.
            input_ma = ma if efficiency == 1 else ma*v/(vin*efficiency)
            loads[source] += input_ma
            result[key]['lossMw'] = round(vin*input_ma-v*ma,3)
    return dict(rails=result, led=leds, checkedVoltages=len(data.get('limits', {})))
