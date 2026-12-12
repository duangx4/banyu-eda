"""Electrical net identity is independent of how each connection is drawn."""
from dataclasses import dataclass, asdict
import re


@dataclass(frozen=True)
class Net:
    name: str
    role: str


NETS = {
    'GND': Net('GND','ground'), 'VBUS': Net('USB_5V','power'),
    'BAT': Net('BAT_POS','power'), 'VLED': Net('VCC_RUN','power'),
    'CHG_BAT': Net('BAT_CHG','branch'), 'CLK': Net('555_OUT','signal'),
    'ENV': Net('LED_ENV','signal'), 'TIM': Net('555_TIMING','local'),
    'SENSE': Net('LED_ISENSE','local'),
    **{n:Net(n,'local') for n in ('CC1','CC2','CTRL','PROG','LED_A')},
}


def marker(key, x, y, *, direction=None, adjacent=False):
    net = NETS[key]
    if not re.fullmatch(r'[A-Z0-9_]+', net.name):
        raise ValueError(net.name)
    if direction and (net.role!='signal' or direction not in ('IN','OUT','BI') or adjacent):
        raise ValueError('port direction incompatible with connection')
    kind = {'power':'Power','ground':'Ground','branch':'Power'}.get(net.role, 'label')
    if direction:
        kind = direction
    if adjacent:
        kind = 'wire'
    # No fixed-width frame: fall back to an ordinary native label for long names.
    if kind in ('IN','OUT','BI') and len(net.name)>8:
        kind = 'label'
    return dict(**asdict(net),kind=kind,x=x,y=y)


def contract(spec):
    pins = {r:{p:NETS[n].name if n else '' for p,n in v['pins'].items()} for r,v in spec.items()}
    ground = pins['J1'].pop('SH')
    pins['J1'].update({'1':ground, '2':ground})
    pins['D1'] = {'1':'LED_A', '2':'LED_ISENSE'}
    return pins
