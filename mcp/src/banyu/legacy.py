"""Read existing BoardKit sessions and tickets, with no checkout or editing stack."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from shapely.geometry import LineString
from shapely.ops import unary_union

from .core.values import MIL_MM as MIL, require
from .workspace.project import observation_inventory, read_observation, stable_read
from .verification.reports import _load as load

RUNS = Path(__file__).resolve().parents[2] / 'native-replay'


def read_board(data):
    board = read_observation(data)
    # Legacy handoffs used the narrower two-layer editing subset.
    for (kind, _), row in board.pcb.items():
        require(kind not in ('PAD', 'REGION'), '旧交接不支持独立孔或区域')
        if kind == 'LAYER' and row['layerType'] == 'SIGNAL':
            require(not row['use'], '旧交接不支持内层')
    return board


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def copper(board):
    def mm(v):
        return round(v*MIL,4)
    lines,vias = [],[]
    for (kind, _), row in board.pcb.items():
        if kind == 'LINE' and row['layerId'] in (1,2):
            lines.append([row['netName'],row['layerId'],mm(row['startX']),-mm(row['startY']),
                          mm(row['endX']),-mm(row['endY']),mm(row['width'])])
        if kind == 'VIA':
            vias.append([row['netName'],mm(row['centerX']),-mm(row['centerY']),mm(row['holeDiameter']),mm(row['viaDiameter'])])
    return lines,vias


def group_lines(lines):
    groups = defaultdict(list)
    for net, layer, x,y,u,v,width in lines:
        # Match copper()'s 0.0001 mm grid so merging collinear diagonals stays exact.
        coords = [(round(a*10000),round(b*10000)) for a,b in ((x,y),(u,v))]
        groups[net,layer,width].append(LineString(coords))
    return {key:unary_union(value) for key,value in groups.items()}


def lock_geometry(board):
    # Compare the geometry covered by native locks, not primitive IDs or file order.
    from types import SimpleNamespace
    return copper(SimpleNamespace(pcb={key:r for key,r in board.pcb.items()
                                       if key[0] in ('LINE','VIA') and r.get('locked')}))


def part_inventory(board):
    parts = board.inventory()['parts']
    for item in parts.values():
        item['pads'].sort(key=lambda p:(p['pin'],p['layer'],p['xMm'],p['yMm'],p['net'] or ''))
    return parts


def inspect_boards(boards):
    require(len(boards) in (2,3),'需要原版、接手版和可选候选版')
    for board in boards:
        require(boards[0].edge.equals(board.edge),'板框不一致，请先核对板卡')
    items = [part_inventory(b) for b in boards]
    def diff(i,j):
        a,b = boards[i],boards[j]
        left,right = items[i],items[j]
        require(left.keys() & right.keys(),'无共同位号，请确认同一工程')
        parts = sorted(k for k in left.keys() | right.keys() if left.get(k)!=right.get(k))
        locked = changed(lock_geometry(a),lock_geometry(b))
        return sorted(set(changed(copper(a),copper(b))) | set(locked)),parts,locked
    locks,touched,locked = diff(0,1)
    edits,moved,relocked = diff(1,2) if len(boards)==3 else ([],[],[])
    conflicts = sorted(set(locks) & set(edits))
    collisions = sorted(set(touched) & set(moved))
    status = 'conflict' if conflicts or collisions else 'no_overlap'
    # A second edit is a rollback only if it restores the original geometry and locks.
    remaining,parts,_ = diff(0,2) if conflicts or collisions else ([],[],[])
    return dict(status=status if len(boards)==3 else 'baseline',
                scope='routing_and_component_inventory_only',sha256=[b.digest for b in boards],
                reverted=sorted(set(conflicts)-set(remaining)),revertedParts=sorted(set(collisions)-set(parts)),
                protectionLockChanges=locked,candidateLockChanges=relocked,
                protected=locks,changed=edits,conflicts=conflicts,protectedParts=touched,
                changedParts=moved,partConflicts=collisions)


def changed(before, after):
    # IDs can all change between native rebuilds. Compare unions in BoardKit's 0.0001 mm grid.
    (a,av),(b,bv) = before,after
    left,right = group_lines(a),group_lines(b)
    nets = {k[0] for k in left.keys() | right.keys()
            if k not in left or k not in right or not left[k].equals(right[k])}
    holes = Counter(map(tuple,av))
    holes.subtract(map(tuple,bv))
    nets.update(row[0] for row,count in holes.items() if count)
    return sorted(nets)


def session_folder(session):
    require(isinstance(session,str) and re.fullmatch(r'desk-work-[a-z0-9_-]{8,32}',session),'接手编号无效')
    folder = RUNS/session
    require(folder.is_dir() and folder.resolve()==folder,'接手副本不存在')
    return folder


def project_session(project):
    path = Path(project).absolute()
    if not path.is_relative_to(RUNS):
        return None
    parts = path.relative_to(RUNS).parts
    if not parts or not parts[0].lower().startswith('desk-work-'):
        return None
    require(len(parts)==4 and parts[1].lower()=='edit' and path.resolve()==path,'接手副本的工程目录层级不符')
    return parts[0].lower()


@dataclass(frozen=True)
class SavedCopy:
    project: Path
    base: bytes
    current: bytes
    outside: list
    plan: dict
    receipt: dict | None
    created: bytes
    inventory: dict

    @property
    def resaved(self):
        return (self.receipt is not None or self.base!=self.created) and self.created!=self.current

    def save_review(self):
        if self.resaved:
            return inspect_boards([read_board(raw) for raw in (self.base,self.created,self.current)])


def read_session(session):
    folder = session_folder(session)
    manifest = folder/'session.json'
    original = folder/'original.epcb2'
    require(manifest.resolve()==manifest and original.resolve()==original,'接手记录不能是链接')
    require(manifest.is_file() and original.is_file(),'接手记录不完整，不能作为普通工程打开')
    record = load(manifest)
    projects = list((folder/'edit').glob('*/*.eprj3'))
    require(len(projects)==1 and projects[0].resolve()==projects[0],'副本工程不唯一或路径已改变')
    project = projects[0]
    plan,inventory = observation_inventory(project)
    require(not plan['excludedPanelCount'], '旧交接不支持拼板')
    require(all(plan[k]==record[k] for k in ('pcbId','sheetId','project','pcb')),'副本板卡或图页已改变')
    pcb = plan['pcb']
    base = created = stable_read(original)
    require(sha256(base).hexdigest()==record['files'][pcb],'原版指纹不匹配')
    require(read_board(created).pcb['DOCHEAD', None]['uuid'] == plan['pcbId'], '初始副本板卡不匹配')
    if 'revision' in record:
        require('openedSha256' not in record and not (folder/'opened.epcb2').exists(),'副本包含两套初始记录')
        prior = folder/'parent.epcb2'
        require(prior.resolve()==prior,'改版来源不能是链接')
        base = stable_read(prior)
        receipt = record['revision']
        require(sha256(base).hexdigest()==receipt['source']['pcbSha256'] and
                receipt['match']['binding']==digest(record['files']) and
                receipt['match']['pcbSha256']==record['files'][pcb],'改版来源已变化')
        # Earlier receipts only stored a parent. Never silently lose the first round of a new chain.
        initial = folder/'baseline.epcb2'
        expected = receipt.get('base',receipt['source'])['pcbSha256']
        if expected!=receipt['source']['pcbSha256']:
            require(initial.resolve()==initial and initial.is_file(),'缺少初始 PCB 快照')
            base = stable_read(initial)
            require(sha256(base).hexdigest()==expected,'初始 PCB 快照已变化')
        else:
            require(not initial.exists() and not receipt.get('retained'),'改版来源与初始快照不符')
    else:
        require(not any((folder/name).exists() for name in ('parent.epcb2','baseline.epcb2')),
                '缺少改版记录，不能丢弃保存复核依据')
        opened = folder/'opened.epcb2'
        if 'openedSha256' in record:
            require(opened.is_file() and opened.resolve()==opened,'缺少打开时的 PCB 快照')
            base = stable_read(opened)
            require(sha256(base).hexdigest()==record['openedSha256'] and
                    read_board(base).pcb['DOCHEAD',None]['uuid']==record['pcbId'],'打开时的 PCB 快照已变化')
        else:
            require(not opened.exists(),'缺少打开时的 PCB 记录')
    current = stable_read(project.parent/pcb)
    require(sha256(current).hexdigest()==plan['files'][pcb],'副本正在保存')
    read_board(current)
    require(read_board(base).pcb['DOCHEAD', None]['uuid'] == plan['pcbId'], '旧副本原版身份不一致')
    others = set(plan['files']) | set(record['files'])
    outside = sorted(n for n in others-{pcb,plan['project']} if plan['files'].get(n)!=record['files'].get(n))
    return SavedCopy(project,base,current,outside,plan,record.get('revision'),created,inventory)


def validate_session(session,hashes):
    if not session:
        return
    copy = read_session(session)
    require(not copy.outside,'原理图或其他文件也有变化，先单独核对，不能生成或沿用交接单')
    require(hashes[:2]==[sha256(d).hexdigest() for d in (copy.base,copy.current)],'副本又有保存，旧交接单已过期')
    if check:=copy.save_review():
        overlap = check['conflicts']+check['partConflicts']
        require(not overlap,'本次保存改动了保护项：'+'、'.join(overlap[:12])+'。暂停交接，请核对副本。')


def read_manifest(ticket):
    require(isinstance(ticket,str) and re.fullmatch(r'desk-[0-9a-f]{64}',ticket),'需要完整桌面交接单号，不接受路径')
    folder = RUNS/ticket
    path = folder/'ticket.json'
    require(path.resolve()==path and path.is_file() and path.stat().st_size<2048,'本机不存在该交接单或文件异常')
    manifest = load(path)
    require('desk-'+digest(manifest)==ticket and manifest['schema']==1,'交接单校验失败')
    return manifest


def verify(ticket,*,bound_session=None,bound_hashes=None):
    manifest = read_manifest(ticket)
    folder = RUNS/ticket
    hashes = manifest['sha256']
    require(len(hashes) in (2,3),'交接单输入数量不符')
    if bound_session is not None or bound_hashes is not None:
        require(bound_session and manifest['session']==bound_session and hashes[:2]==bound_hashes,
                '交接单不属于当前副本或启动版本')
    boards = []
    for i,expected in enumerate(hashes):
        path = folder/f'{i}.epcb2'
        require(path.resolve()==path,'交接快照不能是链接')
        data = stable_read(path)
        require(sha256(data).hexdigest()==expected,'交接快照已变化')
        boards.append(read_board(data))
    identity = boards[0].pcb['DOCHEAD', None]['uuid']
    require(all(board.pcb['DOCHEAD', None]['uuid'] == identity for board in boards), '交接快照板卡不匹配')
    result = inspect_boards(boards)
    validate_session(manifest['session'],hashes)
    return dict(result,synthetic=manifest['synthetic'],source='working_copy' if manifest['session'] else 'snapshot',
                fabricationApproved=False)
