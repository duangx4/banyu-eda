"""Local evidence extraction for text PDFs. Drawing support is deliberately format-specific."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess

from .design import require


def single(rows, message):
    require(len(rows) == 1, message)
    return rows[0]


def orderable(pages, mpn):
    require(re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{2,49}', mpn), '请给出完整订购型号')
    hits = []
    for number, text in pages.items():
        if 'PACKAGE OPTION ADDENDUM' not in text:
            continue
        for line in text.splitlines():
            if line.split()[:1] != [mpn]:
                continue
            match = re.search(r'([\w-]+) \(([A-Z0-9]{2,6})\)\s*\|\s*(\d+)\b', line)
            require(match, f'第 {number} 页订购表封装列不明确')
            package, drawing, count = match.groups()
            hits.append(dict(page=number, mpn=mpn, package=package, drawing=drawing, count=int(count)))
    return single(hits, '订购表中没有唯一的完整型号匹配，不能按前缀猜封装')


def pin_rows(rows, count):
    header = [(v or '').upper().strip(' .') for v in rows[0]]
    name, num = header.index('NAME'), header.index('NO')
    pins, thermal = {}, None
    for row in rows[1:]:
        label = ' '.join((row[name] or '').split())
        numbers = (row[num] or '').strip()
        if re.fullmatch(r'(?:Exposed )?(?:Thermal )?Pad(?:\(\d+\))?', label, re.I):
            require(thermal is None and not numbers, '特殊焊盘编号需人工核对')
            thermal = ' '.join((row[-1] or '').split())
            continue
        require(re.fullmatch(r'[A-Za-z0-9_+/-]{1,40}', label), '不支持的引脚名称或多行单元格')
        for pin in re.split(r'\s*,\s*', numbers):
            require(re.fullmatch(r'[1-9][0-9]*', pin) and pin not in pins, '引脚编号缺失或重复 '+pin)
            pins[pin] = label
    require(set(pins) == {str(i+1) for i in range(count)}, '引脚表与订购表脚数不一致')
    return pins, thermal


def pin_table(pdf, pages, part):
    tables = []
    for page, text in pages.items():
        if not re.search(r'Pin\s*Functions', text, re.I):
            continue
        for table in pdf.pages[page-1].find_tables({'text_x_tolerance':1}):
            rows = table.extract(x_tolerance=1)
            for i, row in enumerate(rows[:3]):
                header = {(v or '').upper().strip(' .') for v in row}
                if {'NO','NAME'} <= header:
                    tables.append((page, table.bbox[1], rows[i:]))
    page, top, rows = single(tables, '缺少唯一可解析的引脚表')
    pins, thermal = pin_rows(rows, part['count'])
    return dict(page=page, pins=pins, thermalNote=thermal, tableTop=top)


def top_view(words, part, table):
    # Split adjacent package drawings using their headings, not the text reading order.
    labels = [w for w in words if w['text'].lower() == 'package' and w['top'] < table['tableTop']]
    heads = [w for w in words if w['text'] == part['drawing'] and any(
        abs(w['top']-p['top']) < 3 and 0 <= p['x0']-w['x1'] < 10 for p in labels)]
    head = single(heads, '找不到对应封装的顶视图标题')
    centers = sorted(p['x0'] for p in labels if abs(p['top']-head['top']) < 15)
    center = min(centers, key=lambda x:abs(x-head['x1']))
    region = [w for w in words if head['top']-1 <= w['top'] < table['tableTop']-10 and
              min(centers, key=lambda x:abs(x-(w['x0']+w['x1'])/2)) == center]
    view = single([w for w in region if w['text'].lower() == 'top'], '顶视图缺失或方向不明')
    caption = ' '.join(w['text'] for w in region if w['top'] < view['top'])
    require(f"{part['count']}-Pin" in caption and part['package'] in caption, '顶视图与订购表封装不符')
    body = [w for w in region if w['top'] > view['top']+5]
    nums = [w for w in body if w['text'].isdigit()]
    require(len(nums) == part['count'] and {w['text'] for w in nums} == table['pins'].keys(),
            '引脚图缺失、重复或为图片，无法与引脚表交叉核对')
    mapping = {}
    for n in nums:
        left = n['x0'] < center
        near = [w for w in body if abs(w['top']-n['top']) < 6 and
                (w['x1'] < n['x0'] if left else w['x0'] > n['x1'])]
        key = n['text']
        label = single(near, '引脚图标注不明确 '+key)['text']
        require(table['pins'][key] == label, '引脚图与表格冲突 '+key+' '+label)
        mapping[key] = label
    for left in (True, False):
        col = sorted((w for w in nums if (w['x0'] < center) == left), key=lambda w:w['top'])
        seq = [int(w['text']) for w in col]
        total = part['count']
        expected = range(1,total//2+1) if left else range(total,total//2,-1)
        require(seq == list(expected), '顶视图脚序异常或非双列封装')
    ep = 'Thermal Pad' in caption
    require(ep == any(w['text']=='Thermal' for w in body), '顶视图散热焊盘标注矛盾')
    return dict(page=table['page'], pins=mapping, exposed=ep)


def thermal_pad(part, text, table, view, land):
    require(view['exposed'] == bool(land.get('thermal')), '封装图与焊盘图散热焊盘不一致')
    note = table['thermalNote']
    if note is not None:
        scope = re.search(r'thermal pad is available with the (\w+) package only, not with (\w+) package',
                          ' '.join(text.split()), re.I)
        if scope:
            require(part['drawing'] == scope[1 if view['exposed'] else 2], '散热焊盘脚注与所选封装不符')
        else:
            require(view['exposed'] and text.count('Top View') == 1, '散热焊盘适用范围不明')
    if not view['exposed']:
        return None
    target = re.search(r'\bMust be connected to ([A-Z0-9_]+)\.', note or '')
    require(target and target[1] in table['pins'].values(), '散热焊盘连接要求缺失')
    return dict(number=str(part['count']+1), connectTo=target[1], page=table['page'], landPage=land['page'])


def electrical(pages, drawing):
    result = {}
    number = r'([+\-]?\d+(?:\.\d+)?)'
    labels = {'absolute':'Absolute Maximum Ratings','recommended':'Recommended Operating Conditions',
              'thermal':'Thermal Information'}
    for page, text in pages.items():
        text = text.replace('–','-').replace('−','-')
        for key, title in labels.items():
            match = re.search(r'(?m)^\d+(?:\.\d+)* '+title+r'(?:\(\d+\))?\s*$', text)
            if not match:
                continue
            body = re.split(r'(?m)^\d+\.\d+ [A-Z]', text[match.end():], maxsplit=1)[0]
            require(key not in result, '多组工作条件需分别确认 '+title)
            data = result[key] = dict(page=page)
            if key == 'thermal':
                cols = re.findall(r'\b([A-Z0-9]+) \([A-Z0-9-]+\)',body)
                row = re.search(r'Junction-to-ambient thermal resistance ([0-9. ]+) °C/W',body,re.I)
                if row and cols.count(drawing)==1 and len(row[1].split())==len(cols):
                    data['junctionAmbientCPerW'] = float(row[1].split()[cols.index(drawing)])
                continue
            for field, name, unit in [('vinV',r'(?:Supply Voltage, V|Input voltage, V|VIN|V(?: ,)? V Input Voltage)','V'),
                                       ('voutV',r'(?:Output Voltage, V|V Output Voltage)','V'),
                                       ('junctionC',r'Operating junction temperature, T','°C')]:
                matches = list(re.finditer('^'+name+' '+number+' '+number+' '+unit+'$',body,re.M|re.I))
                if matches:
                    hit = single(matches, '同名参数有多个范围 '+field)
                    low, high = map(float,hit.groups())
                    require(low < high, '范围上下限错误 '+field)
                    data[field] = [low,high]
    return result


def application(pdf, pages):
    notes, components = [], []
    for page, text in pages.items():
        if 'List of Components' in text:
            for rows in pdf.pages[page-1].extract_tables({'text_x_tolerance':1}):
                if rows[0][:2] == ['REFERENCE','DESCRIPTION']:
                    components.extend(dict(page=page, ref=r[0], value=' '.join((r[1] or '').split()),
                                           source=r[2] if len(r)>2 else '') for r in rows[1:])
        for title in ('Typical Application','Programming the Output Voltage','External Component Selection',
                      'Capacitor Selection','Layout Guidelines','Thermal Considerations'):
            start = re.search(r'(?mi)^\d+(?:\.\d+)* '+title+r'\s*$', text)
            if not start:
                continue
            body = re.split(r'(?m)^\d+\.\d+(?:\.\d+)* [A-Z]|^Copyright |^\d+ Submit ',text[start.end():])[0]
            for sentence in re.split(r'(?<=\.)\s+', ' '.join(body.split())):
                if len(sentence)>12 and re.search(r'\b(must|should|recommended|divider|capacitor|inductor|ground|loop|thermal|Figure|regulated)\b',sentence,re.I):
                    notes.append(dict(page=page, topic=title, text=sentence[:450]))
    return dict(exampleComponents=components, notes=notes)


def table_evidence(pdf, pages, report):
    """Recover labelled tables even when the package drawings use a different convention."""
    mpn = report['mpn']
    ordering = [p for p,t in pages.items() if re.search(r'(?i)ordering information|订购信息',t)
                and any(line.split()[:1]==[mpn] for line in t.splitlines())]
    page = single(ordering,'未在订购信息中找到唯一的完整型号')
    report['part'] = dict(mpn=mpn,page=page,package='封装待核',drawing='')
    tables, voltages, notes = [], [], []
    for page,text in pages.items():
        if not re.search(r'(?i)pin assignment|pin description|pin functions|supply voltage|引脚说明|电源电压',text):
            continue
        for rows in pdf.pages[page-1].extract_tables({'text_x_tolerance':1}):
            header = [(v or '').strip(' .').upper() for v in rows[0]]
            if header[:2] in (['PIN','NAME'],['PIN NO','PIN NAME'],['引脚号','名称']):
                pins,aux = pin_rows([['NO','NAME'],*rows[1:]],len(rows)-1)
                tables.append(dict(page=page,pins=pins,thermalNote=aux))
            if all(k in header for k in ['PARAMETER','MIN','MAX','UNIT']):
                for row in rows[1:]:
                    if (row[header.index('PARAMETER')] or '').lower()=='supply voltage' and row[header.index('UNIT')]=='V':
                        lo,hi = [float(row[header.index(k)]) for k in ['MIN','MAX']]
                        require(0<=lo<hi<1000,'供电列范围不明确')
                        voltages.append(dict(page=page,vinV=[lo,hi]))
        for sentence in re.split(r'(?<=\.)\s+', ' '.join(text.split())):
            if re.search(r'(?i)\b(?:shall|should|must)\b.*\b(?:copper|pad|pads|routing)\b',sentence):
                notes.append(dict(page=page,topic='Layout Guidelines',text=sentence[:450]))
    report['table'] = single(tables,'引脚名称和编号表不唯一或无法解析')
    report['application'] = dict(notes=notes,exampleComponents=[])
    if len(voltages)==1:
        report['electrical'] = dict(supplyTable=voltages[0])
    report['issues'].append('仅提取到表格，未核对顶视图及封装尺寸，停止建库')


def ocr_preview(page, folder):
    executable = shutil.which('tesseract') or 'C:/Program Files/Tesseract-OCR/tesseract.exe'
    require(Path(executable).is_file(), 'OCR 需要本机 Tesseract 和英文语言包')
    pictures = [im for im in page.images if im['width']>page.width*.2 and im['height']>page.height*.1]
    area = page.crop(tuple(pictures[0][k] for k in ('x0','top','x1','bottom'))) if len(pictures)==1 else page
    require(max(page.width,page.height)<2600,'OCR 页面尺寸过大')
    image = area.to_image(resolution=min(330,int(4096*72/max(page.width,page.height)))).original
    target = folder/'ocr-source.png'
    image.save(target)
    result = subprocess.run([executable,str(target),'stdout','--psm','11','-l','eng'],
                            capture_output=True,encoding='utf-8',timeout=35)
    require(result.returncode==0,'OCR 失败，检查本机语言包')
    return dict(page=page.page_number,image=target.name,labels=result.stdout.split()[:500],verified=False)


def extract(path, mpn, *, ocr_page=None, output=None):
    import pdfplumber
    from pdfminer.psexceptions import PSException
    from pdfplumber.utils.exceptions import PdfminerException, MalformedPDFException
    try:
        return extract_pdf(path,mpn,pdfplumber,ocr_page,output)
    except (PSException, PdfminerException, MalformedPDFException) as error:
        raise ValueError('PDF 结构不完整、已加密或无法读取') from error


def extract_pdf(path,mpn,pdfplumber,ocr_page,output):
    from .land_pattern import read_land
    require(path.stat().st_size <= 64*1024*1024, 'PDF 超过 64 MiB')
    data = path.read_bytes()
    require(data.startswith(b'%PDF-'), '需要 PDF 文件')
    report = dict(mpn=mpn, sha256=sha256(data).hexdigest(), issues=[], review=[], approved=False)
    with pdfplumber.open(BytesIO(data)) as pdf:
        require(0<len(pdf.pages)<=400, '支持 1 至 400 页的手册')
        if ocr_page is not None:
            require(1<=ocr_page<=len(pdf.pages), 'OCR 页码超出范围')
            report['ocr'] = ocr_preview(pdf.pages[ocr_page-1],output)
        pages = {}
        for page in pdf.pages:
            pages[page.page_number] = page.extract_text(x_tolerance=1)
            page.close()
        report['pages'] = len(pages)
        try:
            require(any(t.strip() for t in pages.values()), '纯扫描件缺少文本层，需复核原图')
            if not any('PACKAGE OPTION ADDENDUM' in page for page in pages.values()):
                table_evidence(pdf,pages,report)
                return report
            part = report['part'] = orderable(pages, mpn)
        except ValueError as e:
            report['issues'].append(str(e))
            return report
        report['application'] = application(pdf,pages)
        try:
            info = report['electrical'] = electrical(pages,part['drawing'])
            for section, field in [('recommended','vinV'),('absolute','vinV'),('thermal','junctionAmbientCPerW')]:
                if field not in info.get(section,{}):
                    report['review'].append('待核工作条件 '+section+' '+field)
            if 'vinV' in info.get('recommended',{}) and 'vinV' in info.get('absolute',{}):
                lo,hi = info['recommended']['vinV']
                a,b = info['absolute']['vinV']
                require(a<=lo<hi<=b,'推荐输入范围超出绝对额定值')
        except ValueError as e:
            report['issues'].append(str(e))
        try:
            report['land'] = read_land(pdf,pages,part)
        except ValueError as e:
            report['issues'].append(str(e))
        try:
            table = report['table'] = pin_table(pdf, pages, part)
            source = pdf.pages[table['page']-1]
            if any(im['width']>source.width*.2 and im['top']<table['tableTop'] and im['height']>source.height*.1
                   for im in source.images):
                raise ValueError(f"第 {table['page']} 页含图片引脚图，需人工核对首脚方向与脚号")
            words = source.extract_words(x_tolerance=1)
            view = report['view'] = top_view(words, part, table)
            if 'land' in report:
                report['thermalPad'] = thermal_pad(part,pages[table['page']],table,view,report['land'])
        except ValueError as e:
            report['issues'].append(str(e))
    return report
