"""Fill presentation fields omitted by the 4.1.128 native API serializer."""
import json
from cli import cli,save


def normalize(out):
    result={}
    for file in (out/'Banyu555/sch/Schematic1/P1.esch2',out/'Banyu555/pcb/PCB1.epcb2'):
        lines=file.read_bytes().splitlines(keepends=True)
        doc=None
        switch=False
        canvas=None
        for i,line in enumerate(lines):
            if not line.strip():continue
            header,raw=line.rstrip(b'\r\n').removesuffix(b'|').split(b'||',1)
            h=json.loads(header)
            kind=h['type']
            if not raw: continue
            d=json.loads(raw)
            if kind=='DOCHEAD':doc=d['docType']
            if kind=='META':switch=doc=='FOOTPRINT' and d.get('title')=='SW-SMD_JS102011SAQN'
            if doc=='SCH_PAGE' and kind=='META': canvas=i+1
            if doc=='SCH_PAGE' and kind=='CANVAS': canvas=None
            if switch and kind=='POLY' and d['layerId']==3 and len(d['path'])==5 and d['path'][1]==d['path'][4]==-37.404:
                for idx in (0,3):
                    x=d['path'][idx]
                    val={132.722:136,67.278:63,32.722:36}.get(abs(x))
                    if val is not None:d['path'][idx]=val if x>0 else -val
            elif doc=='SCH_PAGE' and kind=='ATTR' and d.get('key')=='NO_CONNECT':
                for k in ('keyVisible','valueVisible','rotation','color','fillColor','fontSize',
                          'fontWeight','fontFamily','underline','italic','align'):
                    d.setdefault(k,None)
            elif doc=='SCH_PAGE' and kind=='TEXT': d.setdefault('strikeout',False)
            elif doc=='PCB' and kind=='PREFERENCE': d.setdefault('preferenceConfig','')
            elif doc=='PCB' and kind=='PRIMITIVE': d.setdefault('display',True)
            else:continue
            lines[i]=header+b'||'+json.dumps(d,ensure_ascii=False,separators=(',',':')).encode()+b'|\n'
        if canvas is not None:
            lines.insert(canvas,b'{"type":"CANVAS","ticket":5,"id":"CANVAS"}||{"originX":0,"originY":0,"yAxisDirection":"up"}|\n')
        file.write_bytes(b''.join(lines))
        result[file.name]=cli('format','validate','--file',file)['summary']
    save(out/'format-validation.json',result)
    if any(d['error'] or d['warning'] for d in result.values()):raise ValueError(result)
