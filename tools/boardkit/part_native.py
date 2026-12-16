"""Embed a review-only local device in a fresh native project, without publishing a library."""
import json
from uuid import uuid4

from .design import require
from .land_pattern import compare_pads,pattern_pads
from .native import CLI,ScratchProject,normalize,save


def uid():
    return uuid4().hex[:16]


def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def source(blank,report):
    sheet = [line.removesuffix('|').split('||',1) for line in blank.splitlines() if line.strip()]
    require([json.loads(h)['type'] for h,_ in sheet]==['DOCHEAD','META'],'仅支持新建空白页')
    head = json.loads(sheet[0][1])
    require(head['docType']=='SCH_PAGE','非原理图空页')
    symbol,footprint,device,component = uid(),uid(),uid(),uid()
    title = 'REVIEW_'+report['mpn']
    part = title+'.1'
    lines = []

    def emit(kind,value,key=None):
        header = dict(type=kind,ticket=len(lines)+10)
        if key is not None:
            header['id'] = key
        lines.append(encode(header)+'||'+encode(value))

    def document(kind,key,**fields):
        emit('DOCHEAD',dict(head,docType=kind,uuid=key))
        emit('META',dict(title=title,source='',tags=[],description='REVIEW ONLY',**fields),'META')

    def canvas():
        emit('CANVAS',dict(originX=0,originY=0,yAxisDirection='up'),'CANVAS')

    def primitive(kind,**fields):
        key = uid()
        emit(kind,dict(partId=part,groupId='',locked=False,zIndex=len(lines),yAxisDirection='up',**fields),key)
        return key

    def attr(parent,key,value,x=None,y=None,align='LEFT_BOTTOM',instance=False):
        props = dict(parentId=parent,key=key,value=value,keyVisible=False,valueVisible=x is not None,
                     x=x,y=y,rotation=0,color=None,fillColor=None,fontFamily=None,fontSize=None,
                     fontWeight=False,italic=False,underline=False,align=align)
        if instance:
            emit('ATTR',dict(props,locked=False,zIndex=len(lines),yAxisDirection='up'),uid())
        else:
            primitive('ATTR',strikeout=False,version='2.0',**props)

    pins = report['table']['pins'].copy()
    if ep:=report['thermalPad']:
        pins[ep['number']] = 'EP'
    land = report['land']
    half = land['count']//2
    w,h = max(40,10*max(map(len,pins.values()))),10*(half+1)
    document('SYMBOL',symbol,docType=2)
    canvas()
    emit('PART',dict(title=part,BBOX=[-w,-h,w,h]),part)
    attr('','Symbol',title)
    attr('','Designator','U?')
    primitive('RECT',dotX1=-w,dotY1=-h,dotX2=w,dotY2=h,radiusX=0,radiusY=0,rotation=0,
              strokeColor=None,strokeStyle=None,fillColor=None,strokeWidth=None,fillStyle=None)
    for number,label in pins.items():
        n = int(number)
        left = n<=half or n>land['count']
        row = n-1 if n<=half else land['count']-n if n<=land['count'] else half
        x,y = (-1 if left else 1)*(w+15), h-10-row*20
        pin = primitive('PIN',display=True,x=x,y=y,length=15,rotation=0 if left else 180,color=None,pinShape='NONE')
        attr(pin,'Pin Name',label,4-w if left else w-4,y-5,'LEFT_BOTTOM' if left else 'RIGHT_BOTTOM')
        attr(pin,'Pin Number',number,-w-2 if left else w+2,y+1,'RIGHT_BOTTOM' if left else 'LEFT_BOTTOM')
        attr(pin,'Pin Type','Undefined')

    document('FOOTPRINT',footprint)
    emit('LAYER',dict(layerType='TOP',layerName='Top Layer',use=True,show=True,locked=False,
         activeColor='#FF0000',activateTransparency=1,inactiveColor='#7F0000',inactiveTransparency=1),'["LAYER",1]')
    emit('ACTIVE_LAYER',dict(layerId=1),'ACTIVE_LAYER')
    emit('CANVAS',dict(originX=0,originY=0,unit='mm',gridXSize=10,gridYSize=10,snapXSize=.07874,
                       snapYSize=.07874,gridType='NONE',multiGridType='NONE',highlightValue=.5,
                       layerBrightness='NORMAL'),'CANVAS')
    pads = pattern_pads(land)
    require(pads.keys()==pins.keys(), '引脚与焊盘编号不匹配')
    for number,values in pads.items():
        x,y,dx,dy = [round(v/.0254,5) for v in values]
        emit('PAD',dict(groupId=0,netName='',layerId=1,num=number,centerX=x,centerY=-y,padAngle=0,hole=None,
             defaultPad=dict(padType='RECT',width=dx,height=dy,radius=0),specialPad=[],padOffsetX=0,padOffsetY=0,
             relativeAngle=0,plated=True,padType='NORMAL',topSolderExpansion=0,bottomSolderExpansion=0,
             topPasteExpansion=0,bottomPasteExpansion=0,locked=False,zIndex=int(number),connectMode=None,
             spokeSpace=None,spokeWidth=None,spokeAngle=None,padLen=0),uid())
    for key,value in [('Footprint',title),('Designator','U?')]:
        emit('ATTR',dict(groupId=0,parentId='',layerId=3,x=None,y=None,key=key,value=value,keyVisible=False,
             valueVisible=False,fontFamily='default',fontSize=40,strokeWidth=6,bold=False,italic=False,
             origin='LEFT_BOTTOM',angle=0,reverse=False,expansion=0,mirror=False,locked=False,zIndex=len(lines)),uid())

    attributes = {'Symbol':symbol,'Footprint':footprint,'Designator':'U?','Name':title,
                  'Manufacturer Part':report['mpn'],'Add into BOM':'no','Convert to PCB':'yes'}
    for kind in ('Symbol','Footprint'):
        attributes[kind+'Name'] = encode(dict(name=title,uuid=attributes[kind],source=''))
    document('DEVICE',device,images=[],attributes=attributes)
    lines.extend('||'.join(row) for row in sheet)
    canvas()
    ox,oy = w+150,-h-100
    emit('COMPONENT',dict(partId=part,x=ox,y=oy,rotation=0,isMirror=False,zIndex=1,yAxisDirection='up',
         attrs=dict(Footprints='[]',Devices='[]',Symbols='[]',DeviceName=None,FootprintName=None,
                    pinClass={},differentialPairClass={})),component)
    for key,value in [('Symbol',symbol),('Device',device),('Unique ID','gge1'),('Footprint',footprint),
                      ('Add into BOM','no'),('Convert to PCB','yes'),('Manufacturer Part',report['mpn'])]:
        attr(component,key,value,instance=True)
    attr(component,'Designator','U1',ox-w,oy+h+14,instance=True)
    attr(component,'Name',title,ox-w,oy-h-18,instance=True)
    return '|\n'.join(lines)+'|\n',pins


def build_native(report):
    require(report['draft']['status']=='review' and not report['issues'] and report['library'] is None,
            '仅允许生成已核对的缺库草稿')
    project = ScratchProject('BanyuReview')
    project.new()
    text,pins = source(project.page.read_text('utf8'),report)
    project.page.write_text(text,encoding='utf8',newline='\n')
    check = CLI['cli']('format','validate','--file',project.page)
    save(project.folder/'format.json',check)
    require(not check['summary']['error'] and not check['summary']['warning'],'格式检查失败，见 '+str(project.folder/'format.json'))
    project.stage('sync')
    formats = {f.name:normalize(f) for f in (project.page,project.pcb)}
    actual = project.stage('readDraft')
    require(set(actual['symbols'])==set(actual['pcb'])=={'U1'},'原生草稿应只有一个候选器件')
    symbol,pcb = actual['symbols']['U1'],actual['pcb']['U1']
    require(len(symbol['pins'])==len(pins) and {str(n):name for n,name,*_ in symbol['pins']}==pins,
            '重开后引脚与规格书不符')
    require(symbol['mpn']==report['mpn'] and pcb['footprint']=='REVIEW_'+report['mpn'],'重开后型号或封装名不一致')
    checks = compare_pads(report['land'],pcb['pads'])
    require(max(checks['maxOffsetMm'],checks['maxSizeDeltaMm'])<.005,'原生草稿尺寸复验失败')
    result = dict(project=project.project.as_posix(),pins=len(pins),geometry=checks,formats=formats)
    save(project.folder/'draft-checks.json',result)
    return result
