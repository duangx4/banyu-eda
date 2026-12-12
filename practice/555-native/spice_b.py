"""Execute the RUN test deck built from the native project's BOM, with a local TI model."""
from hashlib import sha256
import os
from pathlib import Path
import re
from string import Template
import sys
from tempfile import TemporaryDirectory

from build import catalog, spec
from cli import HERE, save
from conventions import contract
from verify import require, verify

sys.path.insert(0,str(HERE.parent/'555-breathing/simulation'))
from simulate import (MODEL_HASH, VOLTAGES, load_model, measure, ngspice_model,
                      np, plot_waveforms, simulate)


def run(out):
    verify(out,contract(spec),catalog)
    cache=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.cache')/'competition-workbench/spice/TLC555_6.LIB'
    require(cache.is_file(),'Prepare the TI model locally as described in 555-breathing/simulation')
    model=ngspice_model(load_model(cache))
    deck=(out/'run.cir').read_text('ascii')
    require(deck.count('PWL(0 0 1m 3.7)')==1 and 'R7 LED_ISENSE 0 150\n' in deck,'test fixture mismatch')
    template=Template(deck.replace('PWL(0 0 1m 3.7)','PWL(0 0 1m $VBAT)'))
    cases=[]
    with TemporaryDirectory(prefix='555-RevB-') as tmp:
        for v in VOLTAGES:
            trace,log=simulate(Path(tmp),'RevB',v,{},None,model,template)
            result,origin=measure(trace,v,2.0)
            cases.append(result)
            print(result,flush=True)
            if v==3.7:
                x=np.arange(801)/100
                t,cap,_,_,sense,_=trace.T
                plot_waveforms(out,[('Rev B',x,np.interp(x+origin,t,cap),
                                     np.interp(x+origin,t,sense)*1000/150,result['period_s'])])
    version=re.search(r'ngspice[- ](\d+)',log,re.I)
    save(out/'spice.json',dict(mode='RUN, 25 C, nominal, 18 s; behavioral op amp and LED',
         modelSha256=MODEL_HASH,deckSha256=sha256(deck.encode('ascii')).hexdigest(),
         simulator='ngspice '+(version[1] if version else 'batch'),cases=cases))
    require(all(c['passed'] for c in cases),'transient test failed')


if __name__=='__main__':run(Path(sys.argv[1]))
