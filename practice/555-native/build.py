import sys
from pathlib import Path
from cli import action, HERE, load, save
from conventions import contract
from sheet import POS,drawing,typography
from board import LOC,TEXT,LEGENDS,outline,assembly
from verify import pins,verify
from route import routing
from normalize import normalize

codes = '3151650 131337 221660 424093 6987 116490 105580 105580 105575 137773 14675 114065 114608 86039 86039 77083 77053 77055 97950 77055 72037'.split()
refs = 'J1 J2 SW1 U1 U2 U3 R1 R2 R3 R4 R5 R6 R7 C1 C2 C3 C4 C5 C6 C7 D1'.split()
spec = load(HERE.parent/'555-breathing/design/parts.json')['parts']
catalog = {r:dict(code='C'+n,mpn=spec[r]['mpn'],display=spec[r]['value'],xy=[POS[r][0],-POS[r][1]],angle=POS[r][2])
           for r,n in zip(refs,codes,strict=True)}

if __name__=='__main__':
    out=Path(sys.argv[1]).resolve()
    phases=sys.argv[2:]
    rev_b=phases[:1]==['revB']
    if rev_b:
        from revb import LOC,TEXT,LEGENDS
        phases=phases[1:]
    for phase in phases:
        args = dict(catalog=catalog,expected=contract(spec))
        if phase=='verify':
            print(verify(out,args['expected'],catalog))
            continue
        if phase=='normalize':
            normalize(out)
            continue
        if phase=='format':
            typography(out/'Banyu555/sch/Schematic1/P1.esch2')
            continue
        if phase=='layout': args.update(loc=LOC,text=TEXT,legends=LEGENDS,outline=outline(0))
        if phase=='relabel': args.update(text=TEXT)
        if phase=='route': args.update(routing(load(out/'layout.json')['all'],rev_b=rev_b))
        if phase=='assembly': args.update(assembly=assembly(load(out/'layout.json')['all']))
        if phase=='sync': pins(out,args['expected'],'sch')
        if phase=='wire': args.update(drawing())
        result=action(out,phase,args)
        print(phase,str(result)[:240],flush=True)
        if phase=='check': print('schematic pins',pins(out,args['expected'],'sch'))
