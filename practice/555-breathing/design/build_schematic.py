"""Build the two KiCad schematics using installed KiCad 10 symbol geometry."""
import json
import re
import subprocess
import uuid
from pathlib import Path
from functools import lru_cache
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
DATA = json.loads((HERE / 'parts.json').read_text('utf-8-sig'))
ROOT_ID = DATA['sheet_uuid']
KICAD = Path('C:/Program Files/KiCad/10.0')
SYMBOLS = KICAD / 'share/kicad/symbols'
CLI = KICAD / 'bin/kicad-cli.exe'


def quote(text):
    return json.dumps(str(text), ensure_ascii=False)


def ident(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, '555-breathing/' + key))


def read_expr(text):
    stack = [[]]
    for token in re.findall(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()]+', text):
        if token == '(':
            group = []
            stack[-1].append(group)
            stack.append(group)
        elif token == ')':
            stack.pop()
        else:
            stack[-1].append(token)
    return stack[0][0]


def children(obj, tag):
    return [node for node in obj if isinstance(node, list) and node[0] == tag]


def form(obj):
    return '(' + ' '.join(form(t) if isinstance(t, list) else t for t in obj) + ')'


@lru_cache
def library_symbol(lib_id):
    lib, name = lib_id.split(':')
    source = (SYMBOLS / (lib + '.kicad_sym')).read_text('utf-8')
    start = source.index('\n\t(symbol "' + name + '"') + 1
    end = source.index('\n\t)\n', start) + 3
    expr = read_expr(source[start:end])
    parent = children(expr, 'extends')
    if parent:
        base_name = json.loads(parent[0][1])
        base = library_symbol(lib + ':' + base_name)
        expr = resolve_alias(base, expr, name, base_name)
    expr[1] = quote(lib_id)
    return expr


def resolve_alias(base, derived, name, base_name):
    fields = {n[1]:n for n in children(derived,'property')}
    inherited = []
    for n in base[2:]:
        if not isinstance(n,list):
            continue
        if n[0] == 'symbol':
            original = json.loads(n[1])
            inherited.append(['symbol',quote(name+original[len(base_name):]),*n[2:]])
        elif n[0] == 'property':
            inherited.append(fields.pop(n[1],n))
        else:
            candidates=children(derived,n[0])
            inherited.append(candidates[0] if candidates else n)
    return ['symbol', quote(name), *inherited, *fields.values()]


def pins(lib):
    result={}
    for sub in children(library_symbol(lib),'symbol'):
        for pin in children(sub,'pin'):
            number=json.loads(children(pin,'number')[0][1])
            name=json.loads(children(pin,'name')[0][1])
            x,y,theta=map(float,children(pin,'at')[0][1:])
            result[number]=(round(x/1.27),-round(y/1.27),int(theta),name,pin[1])
    return result


# Coordinates are expressed on a 50-mil grid. The source is one A4 sheet.
PLACEMENT = {
    'J1':(26,40,0), 'J2':(146,42,180), 'SW1':(169,42,0),
    'U1':(93,42,0), 'U2':(74,101,0), 'U3':(170,103,0),
    'R1':(54,53,0), 'R2':(44,56,0), 'R3':(82,53,0),
    'R4':(74,122,270), 'R5':(120,101,90), 'R6':(135,112,0),
    'R7':(202,126,0),
    'C1':(69,47,0), 'C2':(113,51,0), 'C3':(51,116,0), 'C4':(40,101,0),
    'C5':(99,91,0), 'C6':(149,112,0), 'C7':(191,90,0), 'D1':(190,103,180),
}
# Horizontal field offsets, relative to symbol centres. Text is left justified.
FIELDS = {
    'J1':(-8,-16), 'J2':(2,5), 'SW1':(-4,-8), 'U1':(6,-10),
    'U2':(6,-13), 'U3':(3,-9), 'D1':(7,-5), 'R4':(2,3),
    'R5':(2,-6), 'C4':(1.8,0), 'R1':(2,-1), 'R2':(2,-1),
    'C7':(2,0)
}


def mm(x):
    return f'{x*1.27:.4f}'.rstrip('0').rstrip('.') or '0'


def point_str(p):
    return mm(p[0])+' '+mm(p[1])


def physical(pin):
    ref, number = pin.split('.')
    x,y,angle = PLACEMENT[ref]
    dx,dy,*_ = pins(DATA['parts'][ref]['symbol'])[number]
    for _ in range(angle//90):
        dx,dy=dy,-dx
    return (x+dx, y+dy)


def pathpoint(p):
    return physical(p) if isinstance(p,str) else p


# All junctions are generated from shared wire endpoints.
WIRES = [
    ['J1.A9',(42,34),(42,28),(69,28),(93,28),'U1.4'],
    [(69,28),'C1.1'],
    ['J1.A5',(54,44),'R1.1'], ['J1.B5',(44,46),'R2.1'],
    ['J1.SH',(20,65),(26,65),(44,65),(54,65),(69,65),(82,65),(93,65),(113,65),(119,65)],
    ['J1.A12',(26,65)],['R2.2',(44,65)],['R1.2',(54,65)],['C1.2',(69,65)],
    ['R3.2',(82,65)],['U1.2',(93,65)],['C2.2',(113,65)],
    ['U1.5',(82,44),'R3.1'],['U1.3',(113,40),(119,40)],[(113,40),'C2.1'],
    ['J2.1',(157,42),'SW1.2'],['J2.2',(153,40),(153,34),(158,34)],
    ['SW1.1',(179,40),(179,34),(195,34)],['SW1.3',(183,44),(183,49),(195,49)],
    ['U2.8',(76,81),(99,81),'C5.1'],['C5.2',(99,96),(104,96)],
    ['U2.4',(60,97)],['U2.5',(74,91),(40,91),'C4.1'],
    ['C4.2',(40,134),(51,134),(74,134),(99,134)],
    ['U2.1',(74,113),(78,113)],['C3.2',(51,134)],
    ['U2.6',(59,103),(59,105)],['U2.2',(59,105),(51,105),'C3.1'],
    [(59,105),(59,122),'R4.2'],
    ['U2.3',(92,101),'R5.1'],[(92,101),(92,122),'R4.1'],
    ['R5.2',(135,101),(149,101),'U3.3'],[(135,101),'R6.1'],[(149,101),'C6.1'],
    ['U3.5',(168,81),(191,81),'C7.1'],['C7.2',(191,95),(201,95)],
    ['U3.1','D1.2'],['D1.1',(202,103),(202,119),'R7.1'],
    ['U3.4',(160,105),(160,119),(202,119)],
    ['R6.2',(135,134),(149,134),(168,134),(202,134),(208,134)],
    ['C6.2',(149,134)],['U3.2',(168,134)],['R7.2',(202,134)],
]
# A single horizontal net label gives named routed nets stable names in the PCB.
LABELS = [
   ('VBUS',(57,28),0), ('CC1',(46,44),0), ('CC2',(40,46),0),
   ('PROG',(82,47),180), ('GND',(119,65),0), ('CHG_BAT',(119,40),0),
   ('BAT',(153,42),0),('GND',(158,34),0),('CHG_BAT',(195,34),0),
   ('VLED',(195,49),0),('VLED',(83,81),0),('VLED',(60,97),180),
   ('GND',(104,96),0),('GND',(99,134),0),('GND',(78,113),0),('TIM',(59,115),180),
   ('CTRL',(53,91),0),('CLK',(103,101),0),('ENV',(156,101),0),
   ('VLED',(178,81),0),('GND',(201,95),0),('LED_A',(182,103),0),
   ('SENSE',(177,119),0),('GND',(208,134),0),
]
FLAGS = [('VBUS',(62,28)),('GND',(32,65)),('VLED',(189,49))]
NCS = ['U1.1','U2.7']

# Branch the horizontal text labels off their wires so copper connectivity is
# legible at print scale. Leave the entire lower-right title block unobstructed.
label_stubs = {(57,28):(57,24), (46,44):(46,41), (40,46):(40,50),
               (153,42):(157,46), (83,81):(83,78), (178,81):(178,78),
               (53,91):(53,88), (103,101):(103,104), (156,101):(156,98),
               (182,103):(182,106), (177,119):(177,116)}
for net, pos, orientation in LABELS.copy():
    if pos in label_stubs:
        end = label_stubs[pos]
        start = (157,42) if pos==(153,42) else pos
        WIRES.append([start,end])
        LABELS[LABELS.index((net,pos,orientation))] = (net,end,orientation)

def stagger(point):
    if isinstance(point,str):
        return point
    x,y=point
    return (x,y-8 if y>=78 else y)

PLACEMENT={ref:(*stagger((x,y)),a) for ref,(x,y,a) in PLACEMENT.items()}
WIRES=[[stagger(p) for p in path] for path in WIRES]
LABELS=[(name,stagger(p),angle) for name,p,angle in LABELS]


def symbol_instance(ref, part, x, y, angle, rev):
    value=part['value']
    mpn=part['mpn']
    if rev=='v2' and ref==DATA['v2']['ref']:
        value=DATA['v2']['value']
        mpn=DATA['v2']['mpn']
    fields=FIELDS.get(ref,(2.0,-1.0))
    xtext,ytext=x+fields[0],y+fields[1]
    # KiCad stores field orientation relative to its parent orientation.
    text_angle=90 if angle%180 else 0
    def prop(name, content, posx, posy, hide=False):
        attr=' (hide yes)' if hide else ''
        return f'(property {quote(name)} {quote(content)} (at {point_str((posx,posy))} {text_angle}){attr} (effects (font (size 1.05 1.05)) (justify left)))'
    props=[prop('Reference',ref,xtext,ytext),prop('Value',value,xtext,ytext+2),
           prop('Footprint',part['footprint'],x,y,True),prop('MPN',mpn,x,y,True)]
    nodes=' '.join(f'(pin {quote(n)} (uuid {ident(ref+"/pin/"+n)}))' for n in part['pins'])
    return (f'(symbol (lib_id {quote(part["symbol"])}) (at {point_str((x,y))} {angle}) '
            f'(unit 1) (in_bom yes) (on_board yes) (dnp no) (uuid {part["uuid"]}) '
            + ' '.join(props)+' '+nodes+
            f' (instances (project "Breathe" (path "/{ROOT_ID}" (reference "{ref}") (unit 1)))))')


def inside_seg(p, a, b):
    return min(a[0],b[0])<=p[0]<=max(a[0],b[0]) and min(a[1],b[1])<=p[1]<=max(a[1],b[1])


def draw_wires():
    paths=[[pathpoint(p) for p in path] for path in WIRES]
    corners={p for path in paths for p in path}
    corners.update(p for _,p,_ in LABELS)
    corners.update(p for _,p in FLAGS)
    segments=set()
    for path in paths:
        for a,b in zip(path,path[1:]):
            if a[0]!=b[0] and a[1]!=b[1]:
                raise ValueError(f'Diagonal {a} {b}')
            stops=sorted(p for p in corners if inside_seg(p,a,b))
            segments.update(zip(stops,stops[1:]))
    elements=[]
    neighbours={}
    for a,b in sorted(segments):
        elements.append(f'(wire (pts (xy {point_str(a)}) (xy {point_str(b)})) (stroke (width 0) (type default)) (uuid {ident(f"wire/{a}/{b}")}))')
        neighbours[a]=neighbours.get(a,0)+1
        neighbours[b]=neighbours.get(b,0)+1
    for p,count in neighbours.items():
        if count>2 or any(p==pt for _,pt in FLAGS):
            elements.append(f'(junction (at {point_str(p)}) (diameter 0) (color 0 0 0 0) (uuid {ident(f"junction/{p}")}))')
    return elements


def make(rev):
    parts=DATA['parts']
    elements=[f'(kicad_sch (version 20260101) (generator "eeschema") (generator_version "10.0") (uuid {ROOT_ID})',
              '(paper "A4") (title_block (title "USB-C rechargeable breathing light") (rev "'+rev+'") (company "555 hardware practice"))',
              '(lib_symbols']
    for lib in sorted({p['symbol'] for p in parts.values()}|{'power:PWR_FLAG'}):
        elements.append(form(library_symbol(lib)))
    elements.append(')')
    for ref,part in parts.items():
        elements.append(symbol_instance(ref,part,*PLACEMENT[ref],rev))
    elements.extend(draw_wires())
    for name,p,orientation in LABELS:
        justify='left' if orientation==0 else 'right'
        elements.append(f'(global_label {quote(name)} (shape passive) (at {point_str(p)} {orientation}) (effects (font (size 0.9 0.9)) (justify {justify})) (uuid {ident(f"label/{p}")}))')
    for i,(net,p) in enumerate(FLAGS,1):
        ref='#FLG0'+str(i)
        elements.append(f'(symbol (lib_id "power:PWR_FLAG") (at {point_str(p)} 0) (unit 1) (in_bom yes) (on_board yes) (uuid {ident(ref)}) (property "Reference" "{ref}" (at {point_str(p)} 0) (hide yes) (effects (font (size 1 1)))) (property "Value" "PWR_FLAG" (at {point_str((p[0],p[1]-3.5))} 0) (effects (font (size 0.8 0.8)))) (instances (project "Breathe" (path "/{ROOT_ID}" (reference "{ref}") (unit 1)))))')
    for pin in NCS:
        elements.append(f'(no_connect (at {point_str(physical(pin))}) (uuid {ident("nc/"+pin)}))')
    for txt,pos,size in [
        ('USB-C input and 50 mA Li-ion charger',(16,16),1.55),
        ('Protected 1S Li-ion cell / mode selector',(137,16),1.55),
        ('Pin 1 = BAT+     Pin 2 = GND',(137,57),1.05),
        ('CHARGE connects BAT to CHG_BAT. RUN connects BAT to VLED.',(137,61),1.02),
        ('CMOS 555 oscillator',(16,71),1.55),
        ('LED current envelope',(120,71),1.55),
        ('Timing follows 2 ln(2) x R4 x C3.',(16,136),1.05),
        ('LED current follows ENV / R7.',(82,136),1.05),
    ]:
        elements.append(f'(text {quote(txt)} (at {point_str(pos)} 0) (effects (font (size {size} {size})) (justify left)) (uuid {ident("note/"+txt)}))')
    elements.append('(sheet_instances (path "/" (page "1"))) )')
    project_dir=HERE/rev
    project_dir.mkdir(exist_ok=True)
    (project_dir/'Breathe.kicad_sch').write_text('\n'.join(elements)+'\n',encoding='utf-8')
    pro={'meta':{'filename':'Breathe.kicad_pro','version':1},'sheets':[[ROOT_ID,'Root']]}
    (project_dir/'Breathe.kicad_pro').write_text(json.dumps(pro,indent=2)+'\n',encoding='utf-8')


def verify(rev):
    output=HERE/rev
    def run(*args):
        subprocess.run([str(CLI),*map(str,args)],cwd=output, check=True)
    run('sch','export','netlist','--format','kicadxml','-o','netlist.xml','Breathe.kicad_sch')
    sch=ElementTree.parse(output/'netlist.xml')
    observed={}
    for n in sch.findall('.//nets/net'):
        for node in n.findall('node'):
            observed[node.get('ref'),node.get('pin')]=n.get('name')
    errors=[]
    for ref,part in DATA['parts'].items():
        for pin,exp in part['pins'].items():
            net=observed.get((ref,pin))
            if exp is None and (net is None or net.startswith('unconnected-')):
                continue
            if net!=exp:
                errors.append(f'{ref}.{pin}: {net!r} != {exp!r}')
    if errors:
        raise ValueError('\n'.join(errors))
    run('sch','erc','--exit-code-violations','--severity-all','-o','erc.rpt','Breathe.kicad_sch')
    run('sch','export','pdf','-o','schematic.pdf','Breathe.kicad_sch')
    (output/'Breathe.kicad_prl').unlink(missing_ok=True)


if __name__=='__main__':
    for revision in ('v1','v2'):
        make(revision)
        verify(revision)
