from pathlib import Path
import sys,json,time,shutil,os
HERE=Path(__file__).resolve().parent
sys.path.append(str(HERE.parent/'555-native'))
import cli
from cli import ROOT,load,save
REV_C=os.environ.get('BANYU_X1_REV')=='C'
REV_B1=REV_C or os.environ.get('BANYU_X1_REV')=='B1'
REV_B=REV_B1 or os.environ.get('BANYU_X1_REV')=='B'
REV='C' if REV_C else 'B1' if REV_B1 else 'B' if REV_B else 'A'
NAME='BanyuX1' if REV=='A' else 'BanyuX1-'+REV
OUT=ROOT/'native-replay'/os.environ.get('BANYU_X1_RUN',NAME.removeprefix('Banyu'))
if REV_B and OUT.name!=NAME[5:] and not OUT.name.startswith(NAME[5:]+'-'):raise ValueError('isolated revision directory required')
if OUT.resolve().parent!=(ROOT/'native-replay').resolve():raise ValueError('unexpected run directory')
PRJ=OUT/NAME
SCH=PRJ/'sch/Schematic1/P1.esch2'
PCB=PRJ/'pcb/PCB1.epcb2'

def action(stage,**args):
    project=PRJ/(NAME+'.eprj3')
    if stage=='init':
        PRJ.mkdir(parents=True,exist_ok=False)
        save(project,dict(name=NAME,format='folder',ticket=1,g_ticket=1,boards=[],
            config={'defaultSheet':'','settings':{}},profile={key:{} for key in
                ('boards','schematics','sheets','pcbs','panels','blockSymbols','simSchematics','simulations')}))
    if not project.is_file():raise FileNotFoundError(project)
    report={'sessions':[]}
    try:
        with cli.TOOLS['session'](project,report) as sid:
            ready='const p=await eda.dmt_Project.getCurrentProjectInfo();return p && await eda.dmt_Project.waitForReady(p.uuid,2000) ? p.uuid : null;'
            deadline=time.monotonic()+35
            while not (pid:=cli.cli('invoke','--session',sid,'--code',ready)):
                if time.monotonic()>deadline:raise TimeoutError('project not ready')
                time.sleep(.4)
            base=cli.read(cli.HERE/'editor.js')
            code=base[:base.index("if(phase==='place')")]+base[base.index('async function pcbs'):base.index("if(phase==='layout')")]+base[base.index('async function file'):base.index("if(phase==='route'")]+cli.read(HERE/'x1.js')
            code=code.replace('all[ref]={id:c.',"all[all[ref]?ref+'B':ref]={id:c.")
            script=OUT/(stage+'.js')
            script.write_text('const input='+json.dumps(dict(args,phase=stage,pid=pid,revB=REV_B,revC=REV_C),ensure_ascii=False)+';\n'+code,encoding='utf8')
            result=cli.cli('invoke','--session',sid,'--code-file',script,'--timeout','115000')
            for key,data in result.pop('files',{}).items() if isinstance(result,dict) else []:
                if Path(key).name!=key:raise ValueError(key)
                cli.TOOLS['export_file'](data,OUT/key)
            save(OUT/(stage+'.json'),result)
            print(stage,str(result)[:180],flush=True)
            return result
    finally:save(OUT/(stage+'-session.json'),report)

if __name__=='__main__':
    for stage in sys.argv[1:]:
        if stage=='refine' and REV_C:
            from component_rules import refine
            refine()
        elif stage=='eco' and REV_B1:
            from b1 import routes
            routes()
        elif stage=='artwork' and REV_B1:
            import art
            if load(OUT/'drc.json')['errors']:raise ValueError('DRC failed')
            shutil.copyfile(PCB,OUT/'copper.epcb2')
            art.art();art.validate()
        elif stage.startswith('find:'):
            queries=stage.split(':')[1].split(',')
            results=action('find',queries=queries)
            path=OUT/'devices.json'
            save(path,(load(path) if path.exists() else {})|results)
        elif stage=='place':
            from design import catalog
            action(stage,catalog=catalog)
        elif stage=='wire':
            from design import catalog,contract,panels
            if (OUT/'before-wire').exists():raise ValueError('already wired')
            shutil.copytree(PRJ,OUT/'before-wire')
            action(stage,catalog=catalog,expected=contract(),panels=panels)
        elif stage=='format':
            from design import catalog
            attrs=load(OUT/'wire.json');positions=attrs['labels'];ids=attrs['ids']
            contact={(1933,-540):'NRST',(2183,-540):'USER_N',(1887,-570):'GND',(2137,-570):'GND'}
            rows=[]
            for row in SCH.read_text('utf8').splitlines():
                if row.startswith('{') and '||{' in row:
                    head,body=row.removesuffix('|').split('||',1);meta=json.loads(head);d=json.loads(body)
                    if meta['type']=='DOCHEAD':page=d['docType']=='SCH_PAGE'
                    if page and meta['type'] in ('COMPONENT','LINE'):
                        if meta['type']=='COMPONENT' and d.get('x')==1065 and d.get('y') in (-1595,-1700):d['y']-=2
                        for key in ('startY','endY','y'):
                            if d.get(key) in (-1503,-1603,-1618,-1708,-1723):d[key]-=2
                        row=head+'||'+json.dumps(d,ensure_ascii=False,separators=(',',':'))+'|'
                    if page and meta['type']=='ATTR':
                        k=d['key'];p=d['parentId']
                        if k=='NET' and p in positions:
                            x,y,align=positions[p];d.update(x=x,y=y+1,rotation=0,align=align,fontSize=7,valueVisible=True)
                            if (x,y) in contact:d['value']=contact[x,y]
                        if p in ids and k in ('Name','Designator'):
                            ref,x,y=ids[p];r=ref.removesuffix('B');label=catalog[r]['label']
                            if k=='Name':d.update(valueVisible=False)
                            else:d.update(x=x,y=y,align='CENTER_BOTTOM',fontSize=8,rotation=0,valueVisible=True)
                        row=head+'||'+json.dumps(d,ensure_ascii=False,separators=(',',':'))+'|'
                rows.append(row)
            SCH.write_bytes(('\n'.join(rows)).encode())
        elif stage=='layout':
            from placement import LOC,HOLES
            from verify import active
            outlines=[d for k,d in active(PCB,'PCB') if k=='POLY' and d['layerId']==11]
            if len(outlines)>1:
                assert len(outlines)==2 and outlines[0]['path']==outlines[1]['path']
                seen=set();lines=[];doc=None
                for line in PCB.read_bytes().splitlines(keepends=True):
                    h,body=line.rstrip().removesuffix(b'|').split(b'||',1);k=json.loads(h)['type']
                    if k=='DOCHEAD':doc=json.loads(body)['docType']
                    if doc=='PCB' and k in ('POLY','PAD'):
                        if body in seen:continue
                        seen.add(body)
                    lines.append(line)
                PCB.write_bytes(b''.join(lines))
            action(stage,loc=LOC,holes=HOLES,newOutline=not outlines)
        elif stage=='tracks':
            from hashlib import sha256
            data=load(HERE/f'rev{REV}.json');assert not data['failed']
            if REV_B:
                from placement import LOC
                from copper import pads
                allparts=load(OUT/'layout.json')['all']
                assert set(allparts)==set(LOC)
                for r,(x,y,a) in LOC.items():
                    p=allparts[r]
                    assert abs(p['y']*.0254+y)<.005 and abs((p['a']-a+180)%360-180)<.01,r
                assert len(list(pads(allparts)))>=356
            base=OUT/'layout.epcb2'
            if not base.exists() or (REV_B1 and not any(b'"type":"VIA"' in line for line in PCB.read_bytes().splitlines())):shutil.copy2(PCB,base)
            payload=base.read_bytes().rstrip().removesuffix(b'|')+b'|\n'
            switches={f['id']:ref for ref,f in load(OUT/'layout.json')['all'].items() if ref in ('SW1','SW2')}
            from design import contract
            expected=contract();updated=[]
            for row in payload.splitlines():
                if row.startswith(b'{"type":"PAD_NET"'):
                    h,d=row.removesuffix(b'|').split(b'||');_,ref,no,_=json.loads(json.loads(h)['id'])
                    if ref in switches:
                        obj=json.loads(d);obj['padNet']=expected[switches[ref]][no]
                        row=h+b'||'+json.dumps(obj,separators=(',',':')).encode()+b'|'
                updated.append(row)
            payload=b'\n'.join(updated)+b'\n'
            if REV_B:
                from revb import physical
                payload=physical(payload)
            payload=payload.replace(b'"sglPad":{"isOpen":true,"content":[{"layerId":1,"connType":"DIVERGENCE"',b'"sglPad":{"isOpen":true,"content":[{"layerId":1,"connType":"DIRECT"')
            ticket=max(json.loads(row.split(b'||')[0])['ticket'] for row in payload.splitlines() if row)
            def put(kind,net,**fields):
                global ticket,payload
                ticket+=1
                meta=dict(type=kind,ticket=ticket,id=sha256(f'X1:{ticket}'.encode()).hexdigest()[:16])
                body=dict(partitionId='',groupId=0,netName=net,locked=False,zIndex=-1,**fields)
                payload+=('||'.join(json.dumps(obj,separators=(',',':')) for obj in (meta,body))+'|\n').encode()
            def u(x):return round(x/.0254,4)
            for n,l,x,y,a,b,w in data['lines']:
                assert n and n!='GND'
                put('LINE',n,layerId=l,startX=u(x),startY=u(-y),endX=u(a),endY=u(-b),width=u(w))
            for n,x,y in data['vias']:
                put('VIA',n,ruleName='',centerX=u(x),centerY=u(-y),holeDiameter=u(.30),viaDiameter=u(.52),viaType='NORMAL',topSolderExpansion=None,bottomSolderExpansion=None,unusedInnerLayers=[],propagationDelay=0)
            PCB.write_bytes(payload.rstrip().removesuffix(b'|'))
        elif stage=='compare':
            from design import contract
            from verify import pins
            print('pins',pins(OUT,contract(),'sch'))
        else:action(stage)
