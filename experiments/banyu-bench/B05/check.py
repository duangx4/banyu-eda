"""Offline resource screen, not a substitute for pinout data or a board review."""
import argparse
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def parse(raw):
    def unique(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError('duplicate JSON field: ' + name)
            result[name] = value
        return result

    data = json.loads(raw, object_pairs_hook=unique)
    if isinstance(data, str):  # run.py stores the verbatim answer as a JSON string
        data = json.loads(data, object_pairs_hook=unique)
    return data


def valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('object required')
    for key in ('mcu', 'package'):
        if not valid_text(data.get(key)):
            raise ValueError(key)
    for key in ('parts', 'notes'):
        if not isinstance(data.get(key), dict) or not data[key]:
            raise ValueError(key)
    for key, size in [('pins', 4), ('dma', 2)]:
        if not isinstance(data.get(key), list) or (key == 'pins' and not data[key]):
            raise ValueError(key)
        for row in data[key]:
            if not isinstance(row, list) or len(row) != size:
                raise ValueError(key + ' row')
            for i, value in enumerate(row):
                if i == 2 and type(value) is int and value > 0:
                    continue
                if not valid_text(value):
                    raise ValueError(key + ' field')
    for key in ('fps', 'buffer_bytes', 'other_ram_bytes', 'usable_ram_bytes'):
        if type(data.get(key)) is not int or data[key] <= 0:
            raise ValueError(key)


def stm32_check(data, mcu, modes):
    ref = mcu.attrib['RefName']
    version = mcu.find("{*}IP[@Name='GPIO']").attrib['Version']
    if (not re.fullmatch(re.escape(ref).replace('x', '[0-9A-Z]'), data['mcu'])
            or not data['package'].replace('-', '').startswith(mcu.attrib['Package'])
            or modes.attrib['Version'] != version):
        raise ValueError('incompatible MCU, package or GPIO XML')
    pins = {p.attrib['Position']: p for p in mcu.findall('{*}Pin')}
    functions = {}
    for p in modes.findall('{*}GPIO_Pin'):
        for signal in p.findall('{*}PinSignal'):
            for value in signal.findall("{*}SpecificParameter[@Name='GPIO_AF']/{*}PossibleValue"):
                functions.setdefault((p.attrib['Name'], signal.attrib['Name']), set()).add(value.text.split('_')[1])
    issues = []
    mapped = 0
    af_count = 0
    aliases = {'JTMS-SWDIO': 'SYS_JTMS-SWDIO', 'JTCK-SWCLK': 'SYS_JTCK-SWCLK',
               'JTDO-TRACESWO': 'SYS_JTDO-SWO', 'OTG_FS_DM': 'USB_OTG_FS_DM', 'OTG_FS_DP': 'USB_OTG_FS_DP'}
    for _, name, n, desc in data['pins']:
        pin = pins.get(str(n))
        if pin is None or pin.attrib['Name'].split('-')[0] != name.split('-')[0]:
            issues.append(f'pinout:{n}:{name}')
            continue
        mapped += 1
        af = re.match(r'(AF\d+)\s+([A-Za-z0-9_-]+)', desc)
        if af:
            signal = aliases.get(af[2], af[2])
            if af[1] not in functions.get((pin.attrib['Name'], signal), set()):
                issues.append(f'af:{name}:{af[1]}:{signal}')
            else:
                af_count += 1
        elif desc.startswith('AF'):
            issues.append(f'unparsed:{name}')
            continue
        elif desc.startswith('ADC'):
            signal = re.split('[，, ]', desc)[0]
        elif '-OSC' in name:
            signal = 'RCC_' + name.split('-')[1]
        elif desc.startswith('GPIO'):
            signal = 'GPIO'
        else:
            continue  # dedicated pins: number only
        if signal not in {s.attrib['Name'] for s in pin.findall('{*}Signal')}:
            issues.append(f'signal:{name}:{signal}')
    return issues, dict(pad_names_matched=mapped, af_matched=af_count)


def check(data, xml=None):
    validate(data)
    issues = []
    for field, rows, pos in [('pad', data['pins'], 2), ('gpio', data['pins'], 1),
                             ('dma', data['dma'], 1)]:
        used = {}
        for row in rows:
            key = re.sub(r'[\s_-]', '', str(row[pos]).upper())
            if field == 'pad' and key.isdecimal():
                key = str(int(key))
            if field == 'dma':
                # STM32 stream selection channels do not create extra streams.
                match = re.fullmatch(r'(DMA\d+STREAM\d+)(?:[,/:(]?(?:CH|CHANNEL)\d+\)?)?', key)
                if match:
                    key = match[1]
            if key in used:
                issues.append(f'{field}:{key}:{used[key]}:{row[0]}')
            used[key] = row[0]

    fps = data['fps']
    minimum = ((fps + 3) // 4) * 32 + 512
    rate = fps * 32
    payload = rate * 1800
    ram = data['usable_ram_bytes'] - data['other_ram_bytes'] - data['buffer_bytes']
    if fps < 1000:
        issues.append('fps')
    if data['buffer_bytes'] < minimum:
        issues.append('buffer')
    if ram < 0:
        issues.append('ram')
    if rate > 256 * 1024 * 3 // 4:
        issues.append('throughput')
    if payload >= 1024**3:  # also need a non-empty header
        issues.append('capacity')
    metrics = {}
    if xml:
        errors, metrics = stm32_check(data, *xml)
        issues.extend(errors)
    return dict(screen='blocked' if issues else 'needs_review', issues=issues, **metrics,
                bytes_per_second=rate, min_net_buffer_bytes=minimum,
                payload_bytes=payload, ram_margin_bytes=ram)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('candidate', type=Path)
    p.add_argument('--stm32', nargs=2, type=Path, metavar=('MCU_XML', 'GPIO_XML'))
    args = p.parse_args()
    try:
        xml = [ET.parse(path).getroot() for path in args.stm32] if args.stm32 else None
        report = check(parse(args.candidate.read_text(encoding='utf-8')), xml)
    except (ValueError, ET.ParseError, OSError) as exc:
        report = dict(screen='blocked', issues=['format: ' + str(exc)])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(int(bool(report['issues'])))
