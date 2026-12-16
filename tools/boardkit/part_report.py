"""Readable offline evidence with source-page links and a local pad overlay."""
from html import escape
from pathlib import Path

from .land_pattern import pattern_pads


def grid(labels,rows):
    head = ''.join(f'<th>{escape(k)}</th>' for k in labels)
    body = ''.join('<tr>'+''.join(f'<td>{escape(str(v))}</td>' for v in row)+'</tr>' for row in rows)
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def drawing(land,geometry):
    spec = pattern_pads(land)
    parts = []
    half_width = land['span']/2+land['size'][0]/2+.35
    half_height = land['pitch']*land['count']/4+.15
    scale = min(172/half_width,136/half_height)
    for group,pts in [('factory',spec),('library',geometry.get('pads',{}))]:
        for key,(x,y,w,h) in pts.items():
            oval = group=='library' and geometry.get('shapes',{}).get(key)=='OVAL'
            radius = scale*min(w,h)/2 if oval else 0
            parts.append(f'<rect class="{group}" rx="{radius:.2f}" x="{190+scale*(x-w/2):.2f}" y="{150+scale*(y-h/2):.2f}" '
                         f'width="{scale*w:.2f}" height="{scale*h:.2f}"/>')
    for key,(x,y,w,_) in spec.items():
        step = 0 if not x else (1 if x>0 else -1)*(w*scale/2+17)
        parts.append(f'<text x="{190+x*scale+step:.2f}" y="{150+y*scale+4:.2f}">{key}</text>')
    return '<svg role="img" aria-label="焊盘位置和脚号" viewBox="0 0 380 300">'+''.join(parts)+'</svg>'


def render(report,out,pdf):
    def page(n):
        return f'<a href="{escape(pdf.resolve().as_uri())}#page={n}">第 {n} 页</a>'
    title = escape(report.get('mpn','规格书检查'))
    states = dict(blocked='已拦截',review='待复核',compared='已核对库件',extracted='已解析',draft='缺库草稿')
    state = states[report['status']]
    part = report.get('part',{})
    lib = report.get('library') or {}
    geom = lib.get('geometry',{})
    land = report.get('land')
    content = [f'<header><span>板语 / 规格书核对</span><a href="report.json">原始记录</a></header>',
               f'<h1>{title}</h1><p class="status">{state} · 未批准替换或投产</p>']
    if part:
        info = [part['package'],part['drawing'],lib.get('code',''),lib.get('footprint','')]
        content.append('<p>'+escape(' · '.join(filter(None,info)))+' &nbsp; '+page(part['page'])+'</p>')
    for issue in report['issues']+report['review']:
        content.append('<p class="warning">'+escape(issue)+'</p>')
    if 'draft' in report:
        draft = report['draft']
        content.append(f'<p>{escape(draft["limitation"])} <a href="{escape(draft["symbol"])}">符号</a> · '
                       f'<a href="{escape(draft["footprint"])}">封装</a></p>')
        if native:=draft.get('native'):
            url = escape(Path(native['project']).as_uri())
            content.append(f'<p><a href="{url}">嘉立创原生草稿</a> · 重开核对 {native["pins"]} 个引脚及焊盘，'
                           f'最大中心偏差 {native["geometry"]["maxOffsetMm"]} mm。</p>')
    if 'table' in report:
        table = report['table']
        rows = []
        for n,label in sorted(table['pins'].items(),key=lambda row:int(row[0])):
            rows.append([n,label,report.get('view',{}).get('pins',{}).get(n,'待核'),lib.get('pins',{}).get(n,'未核')])
        ep = report.get('thermalPad')
        if ep:
            rows.append([ep['number'],'散热焊盘','EP',lib.get('pins',{}).get(ep['number'],'未核')])
        content.append(f'<section><div><h2>逐脚对照 {page(table["page"])}</h2>'+grid(['脚号','引脚表','顶视图','系统库'],rows))
        if ep:
            checked = lib.get('requiredSameNet',{}).get('verified')
            msg = '已核对同网' if checked else '待接线后复验'
            content.append(f'<p>散热焊盘 {ep["number"]} 应接 {escape(ep["connectTo"])}，{msg}。</p>')
        content.append('</div>')
        if land:
            content.append(f'<div><h2>焊盘图 {page(land["page"])}</h2>'+drawing(land,geom)+
                           '<p class="legend">原厂示例'+(' <b>系统库轮廓</b>' if geom else '')+'</p></div>')
        content.append('</section>')
    if land:
        content.append(f'<h2>尺寸核对 · mm {page(land["outlinePage"])}</h2>')
        dims = [['脚距',land['pitch']],['列中心距',land['span']],['焊盘长',land['size'][0]],['焊盘宽',land['size'][1]]]
        if geom:
            pads = geom['pads']
            actual = [pads['2'][1]-pads['1'][1],pads[str(land['count'])][0]-pads['1'][0],*pads['1'][2:]]
            content.append(grid(['项目','原厂示例','系统库','差值'],
                                [[k,v,f'{a:.4f}',f'{a-v:+.4f}'] for (k,v),a in zip(dims,actual)]))
            content.append(f'<p>库焊盘旋转 {geom["rotation"]}° 后对齐，最大中心偏差 {geom["maxOffsetMm"]} mm。</p>')
        else:
            content.append(grid(['项目','原厂示例'],dims))
        content.append(f'<p>封装最大高度 {land["maxHeight"]} mm。</p>')
        if 'repeatedDimensionLimits' in land:
            low,high = land['repeatedDimensionLimits']
            content.append(f'<p>外形图两组相同的尺寸上下限为 {low} 到 {high} mm，尺寸方向待核。</p>')
    if 'ocr' in report:
        ocr = report['ocr']
        content.append(f'<h2>OCR 辅助核对 {page(ocr["page"])}</h2><img src="ocr-source.png" alt="本机识别原图">'
                       '<p>'+escape(' · '.join(ocr['labels']))+'</p>')
    electrical = report.get('electrical',{})
    for key,label in [('recommended','推荐工作条件'),('absolute','绝对最大额定值'),('thermal','热阻'),('supplyTable','供电参数表 · 适用条件待核')]:
        if key in electrical:
            entry = electrical[key]
            fields = {'vinV':'输入电压 / V','voutV':'输出电压 / V','junctionC':'结温 / °C','junctionAmbientCPerW':'结到环境 / °C/W'}
            rows = [[fields[k],' 到 '.join(map(str,v)) if isinstance(v,list) else v] for k,v in entry.items() if k in fields]
            if rows:
                content.append(f'<h2>{label} {page(entry["page"])}</h2>'+grid(['参数','手册值'],rows))
    app = report.get('application',{})
    items = app.get('exampleComponents',[])
    if items:
        content.append(f'<h2>典型应用示例 {page(items[0]["page"])}</h2><p>需按所选变体和负载重新计算。</p>'+
                       grid(['位号','示例参数','来源'],[(item['ref'],item['value'],item['source']) for item in items]))
    groups = report.get('selection',{}).get('citations',{})
    titles = dict(feedback='反馈设置',passives='外围选择',layout='布局布线',thermal='散热')
    if groups:
        content.append('<h2>OMP 选取的设计依据</h2>')
        for name,ids in groups.items():
            if ids:
                content.append('<h3>'+titles[name]+'</h3>')
            for idx in ids:
                note = app['notes'][idx-1]
                content.append(f'<p>{page(note["page"])} {escape(note["text"])}</p>')
    if app.get('notes'):
        content.append('<details><summary>全部候选摘录</summary>')
        content.extend(f'<p>{page(n["page"])} {escape(n["text"])}</p>' for n in app['notes'])
        content.append('</details>')
    template = Path(__file__).with_name('part_report.html').read_text('utf8')
    (out/'index.html').write_text(template.replace('{title}',title).replace('{content}','\n'.join(content)),encoding='utf8')
