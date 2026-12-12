import json
from collections import Counter
from zipfile import ZipFile

from cli import load,read,save
from simulation import bom,simulate
from conventions import NETS
from sheet import drawing


def pins(out,expected,side):
    data=load(out/(side+'.json'))['components']
    found={}
    for c in data.values():
        ref=c['props']['Designator']
        if ref in found: raise ValueError('duplicate '+ref)
        found[ref]={k:v['net'] for k,v in c['pinInfoMap'].items() if k or v['net']}
    if found!=expected:
        raise ValueError({r:(expected.get(r),found.get(r)) for r in set(expected)|set(found) if expected.get(r)!=found.get(r)})
    return sum(map(len,found.values()))


def active(path,document):
    current={}
    doc=None
    for line in read(path).splitlines():
        if not line.strip():continue
        head,body=line.removesuffix('|').split('||',1)
        meta=json.loads(head)
        if meta['type']=='DOCHEAD':doc=json.loads(body)['docType']
        if doc!=document:continue
        key=(meta['type'],meta.get('id'))
        if body:current[key]=json.loads(body)
        else:current.pop(key,None)
    return [(k,d) for (k,_),d in current.items()]


def require(condition,message):
    if not condition: raise ValueError(message)


def verify(out,expected,catalog):
    result={side:pins(out,expected,side) for side in ('sch','pcb')}
    result['nets']=sorted(n.name for n in NETS.values())
    parts=bom(out)
    final=load(out/'final.json')
    picks=load(out/'place.json')['picks']
    require(parts.keys()==catalog.keys()==final['all'].keys()==picks.keys(),'device set')
    for r,row in parts.items():
        d=final['all'][r]
        require(row['Supplier Part']==catalog[r]['code']==d['code'] and
                row['Manufacturer Part']==catalog[r]['mpn'] and
                row['Footprint']==d['footprint']==picks[r]['footprint'],r+' BOM')
        require(d['model'].split('|')[0]==picks[r]['model'] and picks[r]['model'],r+' 3D')
        for pin,net,*_ in d['pads']:
            require(expected[r].get(pin)==net,r+'.'+pin)
    result.update(bom=len(parts),modelBindings=len(parts),physicalPads=sum(len(d['pads']) for d in final['all'].values()))
    drc=final['detailed']
    require(not load(out/'check.json')['erc'] and not final['errors'] and drc['state']=='passed' and
            drc['totalCount']==drc['failedItems']==0 and not drc['violations'] and drc['groups'] and
            all(g['count']==0 for g in drc['groups']),'reopen checks')
    result.update(erc=0,drc=0,drcGroups=len(drc['groups']),fills=final['fills'])
    require(sorted(z[1] for z in final['fills'])==[1,2] and all(n=='GND' and kind=='solid' and not keep and count>0
            for n,_,kind,keep,count in final['fills']),'copper')
    pcb=active(out/'Banyu555/pcb/PCB1.epcb2','PCB')
    tracks=[d for k,d in pcb if k in ('LINE','POLY','ARC') and d.get('layerId') in (1,2)]
    require(tracks and all(d['netName'] in result['nets'] and d['netName']!='GND' for d in tracks),'GND trace')
    result['tracks']=len(tracks)
    result['vias']=Counter(d['netName'] for k,d in pcb if k=='VIA')
    sch=active(out/'Banyu555/sch/Schematic1/P1.esch2','SCH_PAGE')
    labels=[d for k,d in sch if k=='ATTR' and d['key']=='NET' and d.get('valueVisible') and d.get('value')]
    require(Counter(d['value'] for d in labels)==Counter(s['name'] for s in drawing()['signs'] if s['kind']=='label'),'wire labels')
    require(all(d['rotation']==0 and d['fontSize']==7 for d in labels),'label style')
    result['labels']=[d['value'] for d in labels]
    flags=[d for k,d in sch if k=='ATTR' and d['key']=='Global Net Name']
    ports=[d for k,d in sch if k=='ATTR' and d['key']=='Name' and d.get('value')=='555_OUT']
    require(Counter(d['value'] for d in flags)==Counter(s['name'] for s in drawing()['signs']
            if s['kind'] in ('Power','Ground')),'power or ground flags')
    require(sorted(d['align'] for d in ports)==['LEFT_MIDDLE','RIGHT_MIDDLE'] and
            all(d['valueVisible'] and d['rotation']==0 for d in ports),'signal port labels')
    result['markers']=dict(Ground=sum(d['value']=='GND' for d in flags),
        Power=sum(d['value']!='GND' for d in flags),labels=len(labels),ports=len(ports))
    with ZipFile(out/'Gerber.zip') as z:
        require(not z.testzip() and all(any(p.endswith(ext) for p in z.namelist()) for ext in
                ('.GKO','.GTO','.GTA','.GTL','.GBL','.DRL')),'Gerber')
        result['gerberFiles']=len(z.namelist())
    with ZipFile(out/'assembly.obj.zip') as z:
        require(not z.testzip(),'3D ZIP')
        obj=z.read('Banyu555.obj')
        result['objFaces']=obj.count(b'\nf ')
        require(result['objFaces'] and b'usemtl ' in obj,'empty 3D')
    result['simulation']=simulate(out,parts)
    save(out/'verification.json',result)
    return result
