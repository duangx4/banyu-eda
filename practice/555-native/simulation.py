"""RUN-mode deck and ideal timing check from verified native 555 data."""
import csv
import math
import re
from string import Template

from cli import HERE, read
from conventions import NETS


def bom(out):
    raw=(out/'BOM.csv').read_bytes()
    text=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
    rows=csv.DictReader(text.splitlines(),delimiter='\t' if '\t' in text.splitlines()[0] else ',')
    all_parts={}
    for row in rows:
        refs=row['Designator'].split(',')
        if len(refs)!=int(row['Quantity']): raise ValueError('BOM quantity')
        for ref in refs:
            ref=ref.strip()
            if ref in all_parts: raise ValueError('duplicate '+ref)
            all_parts[ref]=row
    return all_parts


def simulate(out,parts):
    values={}
    for ref,row in parts.items():
        if ref[0] in 'RC':
            values[ref]=row['Value'].removesuffix('Ω').removesuffix('F').replace('M','Meg')
    template=read(HERE.parent/'555-breathing/simulation/breathing.cir.in')
    deck=Template(template).substitute(VBAT='3.7',**values)
    deck=re.sub(r'\b(?:tim|clk|ctrl|vled|sense|env|led_a)\b',lambda m: NETS[m[0].upper()].name,deck)
    (out/'run.cir').write_text(deck,encoding='ascii')
    if not values['R4'].endswith('Meg') or not values['C3'].endswith('u'):
        raise ValueError('Unexpected timing units')
    tau=float(values['R4'][:-3])*float(values['C3'][:-1])
    results=[]
    for supply in (3.0,3.7,4.2):
        dt=.0001
        decay=math.exp(-dt/tau)
        v=0.0
        high=True
        rises=[]
        for i in range(180000):
            target=supply if high else 0
            v=target+(v-target)*decay
            if high and v>=2*supply/3: high=False
            elif not high and v<=supply/3:
                high=True
                rises.append((i+1)*dt)
        period=(rises[-1]-rises[0])/(len(rises)-1)
        if abs(period-2*tau*math.log(2))>3*dt: raise ValueError('timing mismatch')
        results.append({'VCC_RUN':supply,'period_s':round(period,6),'cycles':len(rises)-1})
    return dict(model='Ideal R4/C3 thresholds 1/3 and 2/3, RUN only',tau_s=tau,dt_s=dt,
                results=results,spiceExecuted=False)
