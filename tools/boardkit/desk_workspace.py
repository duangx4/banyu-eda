'''Local-only checkout. Never store a pointer back to the source project in the editable copy.'''
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import mkdtemp, NamedTemporaryFile
from hashlib import sha256
import json
import re

from .delivery import Layout, snapshot
from .design import require
from .handoff import inspect_boards, validate_layers, validate_observation
from .native import RUNS, load, save
from .wish import digest

MAX_PCB = 16 * 1024 * 1024


def stable_read(path):
    require(path.suffix.lower()=='.epcb2' and path.is_file(),'需要已保存的 .epcb2 文件')
    def stamp():
        value = path.stat()
        return value.st_size,value.st_mtime_ns,value.st_ino
    before = stamp()
    require(0<before[0]<=MAX_PCB,'PCB 为空或超过 16 MiB')
    with path.open('rb') as stream:
        data = stream.read(MAX_PCB+1)
    require(len(data)==before[0] and before==stamp(),'正在保存，稍后重新读取')
    return data


def read_board(data):
    return _parse_board(data, validate_layers)


def read_observation(data):
    return _parse_board(data, validate_observation)


def _parse_board(data, validate):
    require(0<len(data)<=MAX_PCB,'PCB 为空或超过 16 MiB')
    # Native editor snapshots can omit the last separator, including after a full save.
    # The shared Layout API in the public base accepts a path, so materialize a
    # short-lived scratch file here. It is removed before returning and never
    # placed beside or inside the project being inspected.
    path = None
    try:
        with NamedTemporaryFile(prefix='banyu-mcp-', suffix='.epcb2', delete=False) as stream:
            path = Path(stream.name)
            stream.write(data)
        board = Layout(path)
    except (json.JSONDecodeError,UnicodeDecodeError) as error:
        raise ValueError('PCB 格式有误或尚未保存完整') from error
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
    require(board.digest == sha256(data).hexdigest(),'PCB 快照指纹不一致')
    validate(board)
    return board


def project_files(path, board):
    """Validate the native project/PCB/schematic pairing without the OMP layout module."""
    if path.parent.name.lower() != 'pcb':
        raise ValueError('需要完整的 .eprj3 目录工程')
    root = path.parents[1]
    files = snapshot(root)
    projects, pcbs, sheets = ([name for name in files if name.lower().endswith(suffix)]
                              for suffix in ('.eprj3', '.epcb2', '.esch2'))
    project, = projects
    pcb, = pcbs
    sheet, = sheets
    doc = load(root/project)
    profile = doc['profile']
    board_id, = profile['boards']
    design, = profile['pcbs'].values()
    sch, = profile['schematics'].values()
    page, = profile['sheets'].values()
    if (doc['format'] != 'folder' or Path(project).name != project or root/pcb != path or
            files[pcb] != board.digest or design['uuid'] != board.pcb['DOCHEAD', None]['uuid'] or
            design['title'] != path.stem or design['board'] != board_id or sch['board'] != board_id or
            page['schematic_uuid'] != sch['uuid'] or page['title'] != Path(sheet).stem or
            Path(sheet).parent.name != sch['name']):
        raise ValueError('需要单板、单页且与 PCB 一致的原生目录工程')
    return dict(root=str(root), project=project, pcb=pcb, files=files,
                pcbId=design['uuid'], sheetId=page['uuid'])


class ProjectChoiceNeeded(ValueError):
    '''The selected directory does not identify one project.'''


def project_in_folder(folder):
    selected = Path(folder).absolute()
    require(selected.is_dir(),'文件夹不存在或无法访问，请重新选择。')
    root = selected.resolve()
    require(root.is_dir(),'无法读取所选工程文件夹')
    projects = [path for path in root.iterdir() if path.suffix.lower()=='.eprj3']
    if not projects:
        raise ProjectChoiceNeeded('这里没有 .eprj3 文件。请选择直接包含该文件的工程目录。')
    if len(projects)!=1:
        raise ProjectChoiceNeeded('这里有多个 .eprj3 文件。请选择只包含一个工程的文件夹。')
    project, = projects
    require(project.is_file() and project.resolve()==project,'工程文件不能是链接或快捷方式')
    return project


def project_inventory(project):
    return _inventory(project, observation=False)[:2]


def observation_inventory(project):
    return observation_snapshot(project)[:2]


def observation_snapshot(project):
    """Keep the board that was parsed and matched to the project fingerprint."""
    return _inventory(project, observation=True)


def _inventory(project, *, observation):
    project = Path(project).absolute()
    require(project.suffix.lower()=='.eprj3' and project.is_file() and project.resolve()==project,
            '请选择本机 .eprj3 目录工程，不能使用链接')
    root = project.parent
    require(not RUNS.is_relative_to(root),'副本目录必须在源工程之外')
    paths = list((root/'pcb').glob('*.epcb2'))
    require(len(paths)==1 and paths[0].resolve()==paths[0],'需要一块独立 PCB')
    require(len(list(root.rglob('*.esch2')))==1,'需要一张原生原理图页（.esch2），请检查工程是否完整。')
    reader = read_observation if observation else read_board
    board = reader(stable_read(paths[0]))
    inventory = board.inventory()
    info = project_files(paths[0],board)
    require(info['project']==project.name,'工程文件名不匹配')
    panels = [n for n in info['files'] if n.lower().endswith('.epan2')]
    if observation:
        info['excludedPanelCount'] = len(panels)
    else:
        require(not panels,'暂不支持拼板工程')
    return dict(info,planId=digest(info)), inventory, board


def preview(project):
    plan,_ = project_inventory(project)
    return plan


def checkout(project,approval,*,parent=None,opened=None):
    plan = preview(project)
    require(plan['planId']==approval,'源工程已变化，请重新预览并确认')
    root = Path(plan['root'])
    RUNS.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix='desk-work-',dir=RUNS))
    dest = folder/'edit'/root.name
    for name in plan['files']:
        source = root/name
        require(source.resolve()==source,'工程中的文件已被替换')
        target = dest/name
        target.parent.mkdir(parents=True,exist_ok=True)
        copyfile(source,target)
    require(snapshot(dest)==plan['files']==snapshot(root),'复制期间工程已改变，未交接')
    raw = stable_read(dest/plan['pcb'])
    require(sha256(raw).hexdigest()==plan['files'][plan['pcb']],'复制后 PCB 已改变')
    (folder/'original.epcb2').write_bytes(raw)
    record = {k:plan[k] for k in ('pcbId','sheetId','files','project','pcb')}
    if opened is not None and opened!=raw:
        require(not parent,'不能混用打开时快照和改版归档')
        require(read_board(opened).pcb['DOCHEAD',None]['uuid']==plan['pcbId'],'打开时的板卡身份不符')
        record['openedSha256'] = sha256(opened).hexdigest()
        (folder/'opened.epcb2').write_bytes(opened)
    if parent:
        receipt,prior,baseline = parent
        require(sha256(prior).hexdigest()==receipt['source']['pcbSha256'] and
                sha256(baseline).hexdigest()==receipt['base']['pcbSha256'] and
                receipt['match']['binding']==digest(plan['files']),'改版来源与验收记录不符')
        record['revision'] = receipt
        (folder/'parent.epcb2').write_bytes(prior)
        if baseline!=prior:
            (folder/'baseline.epcb2').write_bytes(baseline)
    save(folder/'session.json',record)
    return folder.name,dest/plan['project']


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
    plan,inventory = project_inventory(project)
    require(all(plan[k]==record[k] for k in ('pcbId','sheetId','project','pcb')),'副本板卡或图页已改变')
    pcb = plan['pcb']
    base = created = stable_read(original)
    require(sha256(base).hexdigest()==record['files'][pcb],'原版指纹不匹配')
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
    others = set(plan['files']) | set(record['files'])
    outside = sorted(n for n in others-{pcb,plan['project']} if plan['files'].get(n)!=record['files'].get(n))
    return SavedCopy(project,base,current,outside,plan,record.get('revision'),created,inventory)


def reopen(session,*,with_plan=False):
    copy = read_session(session)
    result = copy.project,copy.base,copy.current,copy.outside
    return (*result,copy.plan) if with_plan else result
