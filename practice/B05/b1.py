"""Mechanical ECO on an isolated copy of B. Never edit the baseline."""
import sys,shutil,json
from hashlib import sha256
from x1 import OUT,PRJ,PCB,SCH,NAME,REV_B1,REV_C,HERE,load,save


def start():
    old=OUT.parent/'X1-B'
    original=old/'BanyuX1-B'
    for name,digest in load(old/'verification.json')['files'].items():
        assert sha256(next(original.rglob(name)).read_bytes()).hexdigest()==digest,name
    PRJ.mkdir(parents=True,exist_ok=False)
    project=load(original/'BanyuX1-B.eprj3')
    project['name']=NAME
    save(PRJ/(NAME+'.eprj3'),project)
    shutil.copytree(original/'sch', PRJ/'sch')
    SCH.write_bytes(SCH.read_bytes().replace(b'REV B ',b'REV C ' if REV_C else b'REV B.1 '))
    PCB.parent.mkdir()
    shutil.copyfile(old/'layout.epcb2',PCB)


def routes():
    data=load(HERE/'revB.json')
    lines=data['lines']
    def move(n,old,new):
        found=False
        for row in lines:
            if row[0]!=n:continue
            for i in (2,4):
                if row[i:i+2]==list(old):row[i:i+2]=new;found=True
        assert found,(n,old)
    move('VBAT',(20.6,35),(20.6,35.8))
    lines.append(['VBAT',1,20.6,35.8,20.25,36.15,.14])
    move('BOOT0',(20.65,23.1),(20.65,22.5))
    move('BOOT0',(21.3,23.75),(21.3,23.15))
    move('I2C_SDA',(16.25,24.5),(15.7,24.5))
    move('I2C_SCL',(13.75,24.5),(13.2,24.5))
    move('I2C_SCL',(16.75,21.5),(16.75,20.95))
    move('CAN_H',(2,20.35),(2,21.3))
    move('CAN_H',(2.35,20),(3.3,20))
    move('CAN_L',(2,17.8),(2,18.75))
    move('CAN_L',(2.75,17.05),(3.7,17.05))
    move('CAN_L',(4.5,20.3),(4.05,20.8))
    move('TERM',(.95,19.45),(.95,20.2))
    move('TERM',(1.1,19.3),(1.1,20.05))
    move('TERM',(4.35,19.3),(3.6,20.05))
    move('VCC_3V3',(37.95,23.7),(37.95,24.18))
    move('VCC_3V3',(20.7,26.35),(20.7,26.45))
    for p in lines:
        if p[0]=='SWCLK' and p[1]==1:
            for i in (2,4):
                if p[i:i+2] in ([8.75,13],[9.9,14.15],[15,14.15],[15.55,14.7]):p[i+1]+= .18
    from copper import Board
    from revb import ties
    lines[:]=[a for a in lines if not (a[0]=='IMU_SCK' and a[1]==1 and a[2]<38)]
    move('VCC_3V3',(35.85,25.25),(35.15,25.25))
    data['vias'].remove(['VCC_3V3',35.85,25.25])
    pts=[(33.7,24.25),(35.3,24.25),(35.95,24.9),(36.8,24.9),(37.7,25.8)]
    lines.extend(['IMU_SCK',1,*p,*q,.14] for p,q in zip(pts,pts[1:]))
    repair=['I2C_SDA','I2C_SCL','CAN_RX','CAN_H','CAN_L','TERM','SWCLK','EXT_OK']
    board=Board()
    data['lines']=[t for t in lines if t[0] not in repair]
    data['vias']=[t for t in data['vias'] if t[0] not in repair]
    for n,l,x,y,u,v,w in data['lines']:board.segment(n,[1,2,16].index(l),(x,y),(u,v),w)
    for n,x,y in data['vias']:board.via(n,x,y)
    ties(board,repair)
    print('failed',board.errors)
    assert not board.errors
    data['lines'].extend(t for t in board.lines if t[0] in repair)
    data['vias'].extend(t for t in board.vias if t[0] in repair)
    save(OUT/'b1-paths.json',data)


if __name__=='__main__':
    if not REV_B1 or not __debug__:raise SystemExit('B1 only')
    if 'init' in sys.argv:start()
    elif 'restore' in sys.argv:
        assert OUT.name=='X1-B1'
        shutil.copyfile(OUT.parent/'X1-B/layout.epcb2',PCB)
    else:routes()
