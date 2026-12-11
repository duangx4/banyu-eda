from pathlib import Path
import hashlib
import io
import re
from urllib.request import urlopen
from zipfile import ZipFile

MODEL_URL = "https://www.ti.com/lit/zip/slfj002"
MODEL_HASH = "7c091782cc4931dda4febf25605083f47161c5e1592c076689b04b70dd749034"


def load_model(cache):
    if not cache.exists():
        with urlopen(MODEL_URL, timeout=30) as response:
            with ZipFile(io.BytesIO(response.read())) as archive:
                raw = archive.read("TLC555_6.LIB")
    else:
        raw = cache.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MODEL_HASH:
        raise ValueError("TI has changed TLC555_6.LIB. Review the new model before updating its hash.")
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(raw)
    return raw.decode("ascii").replace("\r\r\n", "\n").replace("\r\n", "\n")


def ngspice_model(source):
    # PSpice VSWITCH uses cubic interpolation of log resistance between VOFF/VON.
    # ngspice 46 fails to resolve three local parameterized VSWITCH declarations.
    blocks = re.split(r"(?im)(?=^\.subckt )", source)
    count = 0
    for i, block in enumerate(blocks):
        if ".MODEL SWN VSWITCH" not in block:
            continue
        switch = re.search(r"(?m)^S1 D S (\S+) (\S+) SWN", block)
        model = re.search(r"(?m)^\.MODEL SWN VSWITCH .*VON = \{([^}]+)\} VOFF = \{([^}]+)\} RON=\{([^}]+)\} ROFF=\{([^}]+)\}.*$", block)
        von, voff, ron, roff = model.groups()
        hi, lo = switch.groups()
        fraction = f"min(max((v({hi},{lo})-({voff}))/(({von})-({voff})),0),1)"
        block = block.replace(switch.group(0), f"Bsw D S I=v(D,S)/(({roff})*pow(({ron})/({roff}),swblend({fraction})))")
        blocks[i] = block.replace(model.group(0), "")
        count += 1
    if count != 3:
        raise ValueError(f"Expected three PSpice switch declarations, found {count}")
    return ".func swblend(x) {x*x*(3-2*x)}\n" + "".join(blocks)
