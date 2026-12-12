"""Pack verified Rev B source and review files; reopen a fresh extraction in the desktop CLI."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import sys

from audit_b import inspect_board
from build import catalog, spec
from cli import HERE, action, load, save
from conventions import contract
from preview import draw
from spice_b import run
from verify import require, verify


def release(out):
    dest=out.with_name(out.name+'-unpacked')
    archive=out/'Banyu555-RevB.zip'
    require(not dest.exists() and not archive.exists(),'use a fresh output path')
    run(out)
    draw(out)
    audit=inspect_board(out)
    require(not audit['nonGroundVias'] and not audit['bottomTracks'],'unexpected layer transition')
    require(audit['minGapMm']>=.3 and not audit['overlaps'],'model clearance')
    require(load(out/'preview.json')['silkMaskGapMm']>=.05,'silk clearance')
    save(out/'mechanical.json',audit)
    sources=['Banyu555/Banyu555.eprj3','Banyu555/pcb/PCB1.epcb2',
             'Banyu555/sch/Schematic1/P1.esch2','Banyu555/sch/Schematic1/Schematic1.ecfg']
    with ZipFile(archive,'x',compression=ZIP_DEFLATED) as z:
        for name in sources:
            z.write(out/name,name)
        for name in ['BOM.csv','Gerber.zip','sheet.png','layers.png','models.png','preview.json',
                     'mechanical.json','verification.json','format-validation.json','spice.json','waveforms.png']:
            z.write(out/name,'review/'+name)
        z.write(HERE/'RevB.md','README.md')
    with ZipFile(archive) as z:
        require(z.testzip() is None,'archive CRC')
        dest.mkdir()
        z.extractall(dest)
        for name in sources:
            require((dest/name).read_bytes()==(out/name).read_bytes(),'archive '+name)
    save(dest/'place.json',load(out/'place.json'))
    expected=contract(spec)
    for phase in ('check','final','model'):
        action(dest,phase,dict(catalog=catalog,expected=expected))
    result=verify(dest,expected,catalog)
    fresh=inspect_board(dest)
    require(fresh==audit and result==load(out/'verification.json'),'reopened board differs')
    save(dest/'mechanical.json',fresh)
    print('Reopened',archive.name, result['erc'], result['drc'], fresh)


if __name__=='__main__':release(Path(sys.argv[1]).resolve())
