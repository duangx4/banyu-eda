"""Read dimensioned, dual-row TI land patterns and compare unmirrored PCB pads in mm."""
from collections import defaultdict
from math import dist, isfinite
import re

from .datasheet import single
from .design import require


def pattern_pads(land):
    half = land['count']//2
    result = {}
    for i in range(half):
        y = (i-(half-1)/2)*land['pitch']
        for n,side in [(i+1,-1),(land['count']-i,1)]:
            result[str(n)] = [side*land['span']/2, y, *land['size']]
    if land['thermal']:
        result[str(land['count']+1)] = [0,0,*land['thermal']]
    return result


def verify_vectors(page, land, scale, bottom):
    # Locate the repeated pad sides independently of the printed dimensions.
    vertical = defaultdict(list)
    lines = [w for w in page.lines if w['bottom'] < bottom and w['stroking_color'] == (0,0.5,1)]
    for w in lines:
        if w['width'] < 0.1:
            vertical[round(w['x0'],1)].append((w['top']+w['bottom'])/2)
    half = land['count']//2
    xs = sorted(x for x,ys in vertical.items() if len(ys) == half)
    require(len(xs) == 4, '无法从矢量图独立读出双列焊盘边界')
    cx = sum(xs)/4
    cy = sum(vertical[xs[0]])/half
    unit = 72/25.4*scale
    positions = pattern_pads(land)
    for number,(x,y,width,height) in positions.items():
        u,v = cx+x*unit,cy+y*unit
        for direction in (-1,1):
            for axis,mid,value in [('x',v,u+direction*width*unit/2),('y',u,v+direction*height*unit/2)]:
                def matches(line):
                    if axis=='x':
                        return line['width']<0.1 and abs(value-line['x0'])<0.6 and line['top']<mid<line['bottom']
                    return line['height']<0.1 and abs(value-line['top'])<0.6 and line['x0']<mid<line['x1']
                require(any(matches(line) for line in lines),'焊盘图比例与标注不符 '+number)
    words = page.extract_words(x_tolerance=1)
    for n in (1,half,half+1,land['count']):
        x,y,*_ = positions[str(n)]
        require(any(w['text']==str(n) and abs(w['top']-cy-y*unit)<20 and (w['x0']-cx)*x>0
                    for w in words), '焊盘图角标或方向不符 '+str(n))


def read_land(pdf,pages,part):
    count = part['count']
    require(6<=count<=64 and count%2==0,'仅支持双列 6 至 64 脚的标注图')
    pattern = rf"\b{part['drawing']}{count:04d}[A-Z]\b"
    def drawing(title):
        return single([(p,t) for p,t in pages.items() if title in t and re.search(pattern,t)],
                      '没有唯一的对应封装图 '+title)
    outline,body = drawing('PACKAGE OUTLINE')
    page,text = drawing('EXAMPLE BOARD LAYOUT')
    require(re.search(pattern,body)[0] == re.search(pattern,text)[0],'外形图和焊盘图版本不同')
    require('dimensions are in millimeters' in body and 'LAND PATTERN EXAMPLE' in text,'缺少毫米单位或焊盘图')
    heading = text.split('LAND PATTERN EXAMPLE')[0]
    height = re.search(r'([\d.]+) mm max height',body)
    scale = re.search(r'SCALE:\s*([\d.]+)X',text)
    require(height and scale,'图纸比例或限高缺失')
    dims = re.findall(r'\b(\d+)X\s*\(([\d.]+)\)', heading)
    size = [float(v) for n,v in dims if int(n)==count]
    pitch = single([float(v) for n,v in dims if int(n)==count-2], '脚距标注不明确')
    require(len(size)==2 and size[0]>=size[1]>0 and pitch>size[1],'焊盘尺寸或脚距不合法')
    require(re.search(rf'\b{count-2}X\s+{re.escape(str(pitch))}0*\b',body),'外形图与焊盘图脚距不符')
    pg = pdf.pages[page-1]
    words = pg.extract_words(x_tolerance=1)
    bottom = single([w['top'] for w in words if w['text']=='LAND'],'焊盘图边界不明确')
    dims = [w for w in words if w['top']<bottom and re.fullmatch(r'\([0-9.]+\)',w['text'])]
    centre = [w for w in dims if abs((w['x0']+w['x1']-pg.width)/2)<pg.width*0.05]
    require(centre,'焊盘列间距缺失')
    span = float(max(centre,key=lambda w:w['top'])['text'][1:-1])
    require(span>size[0], '焊盘列相交')
    ep = None
    if 'THERMAL PAD' in ' '.join(body.split()):
        require(len(centre)==2 and heading.split().count(str(count+1))==1,'散热焊盘编号或宽度不明')
        w = float(min(centre,key=lambda w:w['top'])['text'][1:-1])
        h = float(max(dims,key=lambda d:d['x0'])['text'][1:-1])
        require(0<w<span-size[0] and 0<h<=pitch*count/2,'散热焊盘尺寸异常')
        ep = [w,h]
    land = dict(page=page,outlinePage=outline,count=count,units='mm',maxHeight=float(height[1]),
                size=size,pitch=pitch,span=span,thermal=ep)
    # Two identical stacked limit dimensions are a possible square body, never a placement rule.
    values = [w for w in pdf.pages[outline-1].extract_words(x_tolerance=1)
              if re.fullmatch(r'\d+\.\d+',w['text'])]
    ranges = [(float(b['text']),float(a['text'])) for a in values for b in values
              if abs(a['x0']-b['x0'])<1 and 5<b['top']-a['top']<14 and float(a['text'])>float(b['text'])>=1]
    repeated = [pair for pair in set(ranges) if ranges.count(pair)==2]
    if len(repeated)==1:
        land['repeatedDimensionLimits'] = list(repeated[0])
    verify_vectors(pg,land,float(scale[1]),bottom)
    return land


def compare_pads(land, pads):
    expected = pattern_pads(land)
    require(len(pads)==len(expected) and {str(r[0]) for r in pads}==expected.keys(), 'PCB 焊盘编号缺失、重复或多余')
    actual = {}
    for number,_,x,y,angle,shape,hole in pads:
        require(not hole and shape[0] in ('RECT','OVAL') and angle%90==0, '未支持的焊盘形状或角度')
        w,h = shape[1:3]
        require(all(isfinite(f) for f in (x,y,w,h)) and min(w,h)>0, '无效焊盘尺寸或坐标')
        if angle%180:
            w,h = h,w
        actual[str(number)] = [v*.0254 for v in (x,-y,w,h)]
    # Translate using the outer pins, leaving an off-centre thermal pad observable.
    ref = actual[str(land['count']//2+1)]
    cx,cy = [(a+b)/2 for a,b in zip(actual['1'][:2],ref[:2])]
    points = {n:(x-cx,y-cy,w,h) for n,(x,y,w,h) in actual.items()}
    options = []
    for angle in range(0,360,90):
        offset = max(dist(points[k][:2],v[:2]) for k,v in expected.items())
        delta = max(abs(a-b) for k,v in expected.items() for a,b in zip(points[k][2:],v[2:]))
        options.append(dict(rotation=angle,maxOffsetMm=round(offset,5),maxSizeDeltaMm=round(delta,5),
                            pads={k:[round(f,5) for f in v] for k,v in points.items()}))
        points = {n:(-y,x,h,w) for n,(x,y,w,h) in points.items()}
    best = min(options,key=lambda row:row['maxOffsetMm'])
    best['shapes'] = {str(p[0]):p[5][0] for p in pads}
    fitted = best['pads']
    half = land['count']//2
    for start,sign in [(1,1),(half+1,-1)]:
        for n in range(start,start+half-1):
            pitch = sign*(fitted[str(n+1)][1]-fitted[str(n)][1])
            require(abs(pitch-land['pitch'])<0.01,'库内脚距或焊盘顺序与图纸不符')
    require(best['maxOffsetMm']<0.15 and best['maxSizeDeltaMm']<0.4,'焊盘位置或尺寸与原厂示例差异过大')
    return best
