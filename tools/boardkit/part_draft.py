"""Portable review-only drafts for explicitly supported, independently checked drawings."""
from .design import require
from .land_pattern import pattern_pads


def write_draft(report,folder):
    require(not report['issues'] and report['library'] is None, '已有库命中或证据冲突')
    land = report['land']
    pins = report['table']['pins'].copy()
    require(pins == report['view']['pins'], '草稿引脚与顶视图不符')
    if report['thermalPad']:
        pins[report['thermalPad']['number']] = 'EP'
    pads = pattern_pads(land)
    require(pads.keys()==pins.keys(), '草稿焊盘与符号不符')
    name = 'REVIEW_'+report['mpn']
    half = land['count']//2
    height = (half+1)*1.27
    width = max(7.62,1.27*(max(map(len,pins.values()))+1))
    style = '(effects (font (size 1.0 1.0)))'
    sym = ['(kicad_symbol_lib (version 20211014) (generator banyu)',
           f'(symbol "{name}" (in_bom no) (on_board yes)',
           f'(property "Reference" "U" (id 0) (at 0 {height+4:g} 0) {style})',
           f'(property "Value" "{name}" (id 1) (at 0 {height+1.8:g} 0) {style})',
           f'(property "Footprint" "BanyuReview:{name}" (id 2) (at 0 0 0) (effects (font (size 1 1)) hide))',
           f'(symbol "{name}_1_1"',
           f'(rectangle (start {-width:g} {height:g}) (end {width:g} {-height:g}) (stroke (width 0.2) (type default)) (fill (type background)))']
    fp = [f'(footprint "{name}" (version 20221018) (generator banyu) (layer "F.Cu")',
          '  (attr smd exclude_from_pos_files exclude_from_bom)']
    for key,(x,y,w,h) in pads.items():
        fp.append(f'  (pad "{key}" smd rect (at {x:g} {y:g}) (size {w:g} {h:g}) (layers "F.Cu" "F.Mask"))')
        if int(key)>land['count']:
            sx,sy,a = 0,-height-2.54,90
        else:
            left = int(key)<=half
            row = int(key)-1 if left else land['count']-int(key)
            sx,sy,a = (-1 if left else 1)*(width+2.54),height-2.54*(row+1),0 if left else 180
        sym.append(f'(pin unspecified line (at {sx:g} {sy:g} {a}) (length 2.54) '
                   f'(name "{pins[key]}" {style}) (number "{key}" {style}))')
    sym.append(')))')
    x,y,w,h = pads['1']
    marker = y-h/2-.35
    fp.append(f'  (fp_circle (center {x:g} {marker:g}) (end {x+.1:g} {marker:g}) '
              '(stroke (width 0.1) (type solid)) (fill solid) (layer "F.SilkS")))')
    library = folder/'BanyuReview.pretty'
    library.mkdir()
    (library/(name+'.kicad_mod')).write_text('\n'.join(fp)+'\n',encoding='utf8')
    (folder/'BanyuReview.kicad_sym').write_text('\n'.join(sym)+'\n',encoding='utf8')
    return dict(symbol='BanyuReview.kicad_sym', footprint='BanyuReview.pretty/'+name+'.kicad_mod',
                status='review', limitation='仅符号与铜焊盘草稿，需复核电气类型、阻焊、钢网、外形及装配工艺。')
