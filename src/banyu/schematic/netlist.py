'''Bounded connectivity summaries from saved PCB pads, without the desktop or model bridge.'''


def pin_summary(parts, ref, pin):
    nets = sorted({pad['net'] for part in parts if part['ref']==ref for pad in part['pads']
                   if pad['pin'].upper()==pin and pad['net']})
    if not nets:
        return None
    peers = pad_names(parts,nets,exclude=(ref,pin))
    return dict(ref=ref,pin=pin,nets=nets,peers=peers[:10],peerCount=len(peers))


def pad_names(parts, nets, exclude=None):
    return [part['ref']+'.'+pad['pin'] for part in parts for pad in part['pads']
            if pad['net'] in nets and (part['ref'],pad['pin'].upper())!=exclude]
