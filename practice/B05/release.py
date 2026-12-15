from x1 import OUT,PRJ,PCB,SCH,load,save,cli,HERE,REV_B,REV_B1,REV_C,REV,NAME
from design import contract,catalog
from verify import pins,active
from zipfile import ZipFile,ZIP_DEFLATED
from hashlib import sha256
import sys

def checks():
    expected=contract()
    for ref in ('SW1','SW2'):
        sw=expected[ref]
        assert sw['1']==sw['2'] and sw['3']==sw['4']=='GND' and sw['1']!='GND'
    assert pins(OUT,expected,'sch')==pins(OUT,expected,'pcb')==356
    assert load(OUT/'check.json')['erc']==[]
    report=load(OUT/'final.json');parts=report['all'];details=report['detailed']
    assert report['errors']==[] and details['state']=='passed' and details['totalCount']==0
    assert len(details['groups'])==8 and not any(g['count'] for g in details['groups'])
    assert {l:n for n,l,size in report['fills'] if size}=={1:'GND',2:'GND',15:'GND',16:'VCC_3V3'}
    assert parts.keys()==expected.keys()==cli.TOOLS['bom_parts'](OUT/'BOM.csv')[1].keys()
    for ref,c in parts.items():
        assert c['code']==catalog[ref]['code'] and c['model'],ref
        assert {p[0]:p[1] for p in c['pads'] if p[0]}==expected[ref],ref
    items=active(PCB,'PCB')
    lines=[d for k,d in items if k=='LINE'];vias=[d for k,d in items if k=='VIA']
    assert not any(d['netName']=='GND' for d in lines)
    assert {d['text'] for k,d in items if k=='STRING' and d['layerId']==9}==set(parts)
    assert len([d for k,d in items if k=='PAD'])==4
    assert len([d for k,d in items if k=='POLY' and d['layerId']==11])==1
    with ZipFile(OUT/'Gerber.zip') as z:
        assert z.testzip() is None and all(n in z.namelist() for n in ['Gerber_InnerLayer1.G1','Gerber_InnerLayer2.G2','Gerber_TopAssemblyLayer.GTA','Drill_NPTH_Through.DRL'])
    for f in (SCH,PCB):
        check=cli.cli('format','validate','--file',f)['summary']
        assert not check['error'] and not check['warning']
    summary=dict(rev=REV,eda='JLCEDA Pro 4.1.128',components=len(parts),models=len(parts),pins=356,
        nets=len({v for p in expected.values() for v in p.values() if v}),tracks=len(lines),vias=len(vias),
        groundVias=sum(d['netName']=='GND' for d in vias),groundTracks=0,erc=0,strictDrc=0,groups=details['groups'],
        fills=report['fills'],hardwareTested=False,files={p.name:sha256(p.read_bytes()).hexdigest() for p in PRJ.rglob('*') if p.is_file() and p.suffix in ('.eprj3','.ecfg','.esch2','.epcb2')})
    if REV_B1:
        from clearance import inspect
        mech=inspect(OUT)
        assert not mech['overlaps'] and not mech['belowQuarterMm']
        save(OUT/'mechanical.json',mech)
        summary['minModelXYGapMm']=mech['near'][0][2]
    if REV_C:
        from audit_c import inspect as check_regions
        regions=check_regions(OUT,PCB)
        assert not (regions['imuHoles'] or regions['imuCoreTracks'] or regions['unrelated'])
        assert not any(regions['imuPourAreaMm2']) and not regions['xtalCrossings']
        assert all(regions['shieldPoints']) and regions['usbLocalFill']
        save(OUT/'component-audit.json',regions)
    print(summary);save(OUT/'verification.json',summary)
    return summary

def pack():
    if REV_B:
        from revb import accept
        accept()
    archive=OUT/f'BanyuX1-Rev{REV}.zip'
    with ZipFile(archive,'w',compression=ZIP_DEFLATED) as z:
        for p in PRJ.rglob('*'):
            if p.is_file() and p.suffix in ('.eprj3','.ecfg','.esch2','.epcb2'):z.write(p,p.relative_to(OUT))
        for n in ['BOM.csv','verification.json','models.png','sheet.png','assembly.png','top.png','back.png']:
            z.write(OUT/n,'review/'+n)
        if REV_B:
            for n in ['Gerber.zip','electrical.json','return-map.png','stackup.json']:
                z.write(OUT/n,'review/'+n)
        if REV_B1:z.write(OUT/'mechanical.json','review/mechanical.json')
        if REV_C:z.write(OUT/'component-audit.json','review/component-audit.json')
        z.write(HERE/('ECO.md' if REV_B1 else 'RevB.md' if REV_B else 'README.md'),'README.md')
    with ZipFile(archive) as z:
        assert z.testzip() is None
        dest=OUT.parent/(NAME[5:]+'-unpacked')
        dest.mkdir(exist_ok=False);z.extractall(dest)
        for name in z.namelist():assert (dest/name).read_bytes()==z.read(name)

if __name__=='__main__':
    checks()
    if '--pack' in sys.argv:pack()
