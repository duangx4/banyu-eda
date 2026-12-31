"""Single-board saved projects. No checkout, temp files or editor process."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from ..core.values import project_fingerprint, require
from ..easyeda.board import Layout, split_record, validate_observation

PROJECT_TYPES = {'.eprj3', '.epcb2', '.esch2', '.ecfg', '.epan2'}
MAX_PCB = 16 * 1024 * 1024


def checked_path(path):
    path = Path(path).absolute()
    require('..' not in path.parts and path.resolve(strict=True) == path,
            '工程路径不能经过链接、快捷方式或上级目录')
    return path


def project_in_folder(folder):
    folder = checked_path(folder)
    require(folder.is_dir(), '文件夹不存在或无法访问，请重新选择。')
    projects = [p for p in folder.iterdir() if p.suffix.lower() == '.eprj3' and p.is_file()]
    require(projects, '这里没有 .eprj3 文件。请选择直接包含该文件的工程目录。')
    require(len(projects) == 1, '这里有多个 .eprj3 文件。请选择只包含一个工程的文件夹。')
    return checked_path(projects[0])


def _stamp(info):
    require(stat.S_ISREG(info.st_mode), '工程项必须是普通文件')
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def stable_read(path):
    path = checked_path(path)
    before = _stamp(path.stat())
    if path.suffix.lower() == '.epcb2':
        require(0 < before[-1] <= MAX_PCB, 'PCB 为空或超过 16 MiB')
    with path.open('rb') as stream:
        require(before == _stamp(os.fstat(stream.fileno())), '打开时工程文件已替换')
        data = stream.read(before[-1] + 1)
        after = _stamp(os.fstat(stream.fileno()))
    require(len(data) == before[-1] and before == after == _stamp(checked_path(path).stat()),
            '正在保存，稍后重新读取')
    return data


def _files(root):
    # iterdir propagates access errors, unlike glob on some Python versions.
    for path in checked_path(root).iterdir():
        require(not path.is_symlink() and not path.is_junction(), '工程含链接，无法安全读取')
        if path.is_dir():
            yield from _files(path)
        elif path.suffix.lower() in PROJECT_TYPES:
            yield path


def snapshot(root):
    root = checked_path(root)
    return {path.relative_to(root).as_posix(): sha256(stable_read(path)).hexdigest()
            for path in _files(root)}


def _unique(files, suffix):
    names = [name for name in files if name.lower().endswith(suffix)]
    require(len(names) == 1, f'单板单页工程需要一个 {suffix} 文件，找到 {len(names)} 个')
    return names[0]


def _entry(profile, key):
    entries = profile[key]
    require(isinstance(entries, dict) and len(entries) == 1, f'仅支持单板单页，检查 {key}')
    identifier, item = next(iter(entries.items()))
    require(identifier and identifier == item['uuid'], f'{key} 的 UUID 与索引不匹配')
    return item


def _records(data):
    for number, line in enumerate(data.decode('utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        head, body = split_record(line, number)
        yield json.loads(head)['type'], body


def _document_ids(data, kind):
    for tag, body in _records(data):
        if tag == 'DOCHEAD':
            info = json.loads(body)
            if info['docType'] == kind:
                yield info['uuid']


def _check_schematic(data, sch):
    require(set(_document_ids(data, 'SCH')) == {sch['uuid']}, '原理图配置 UUID 不匹配')
    metadata = None
    for tag, body in _records(data):
        if tag == 'META':
            metadata = json.loads(body) if body else None
    require(metadata and metadata.get('board') == sch['board'], '原理图配置所属板不匹配')


def read_observation(data, *, geometry_only=False):
    require(0 < len(data) <= MAX_PCB, 'PCB 为空或超过 16 MiB')
    board = Layout(data, allow_bottom=geometry_only)
    validate_observation(board, allow_keepouts=geometry_only)
    return board


def observation_snapshot(project, *, geometry_only=False):
    """Parse only bytes that agree with both inventories. Preserve the M10 plan ID."""
    project = checked_path(project)
    root = project.parent
    files = snapshot(root)
    require(_unique(files, '.eprj3') == project.name, '工程文件名不匹配')
    pcb = _unique(files, '.epcb2')
    sheets = sorted(name for name in files if name.lower().endswith('.esch2'))

    def verified(name):
        data = stable_read(root / name)
        require(sha256(data).hexdigest() == files[name], '读取时工程文件已改变，请重新绑定')
        return data

    try:
        doc = json.loads(verified(project.name))
        implicit = 'format' not in doc
        if implicit:
            require(geometry_only and isinstance(doc.get('config'), dict)
                    and isinstance(doc.get('default_sheet'), str) and doc['default_sheet']
                    and isinstance(doc['config'].get('settings'), dict),
                    '需要完整的 .eprj3 目录工程')
        else:
            require(doc['format'] == 'folder', '需要完整的 .eprj3 目录工程')
        profile = doc['profile']
        board_id, design, sch = (_entry(profile, key) for key in ('boards', 'pcbs', 'schematics'))
        pages = profile['sheets']
        require(isinstance(pages, dict) and 1 <= len(sheets) == len(pages) <= 32,
                '图页文件与工程索引数量不符或超过 32 页')
        require(geometry_only or len(sheets) == 1, '多页工程仅开放只读几何与逐页审查')
        board = read_observation(verified(pcb), geometry_only=geometry_only)
        require(design['board'] == sch['board'] == board_id['uuid'], '板与 PCB、原理图身份不匹配')
        require(Path(pcb).parent.as_posix().lower() == 'pcb' and design['title'] == Path(pcb).stem
                and design['uuid'] == board.pcb['DOCHEAD', None]['uuid'], 'PCB 文件与工程身份不匹配')
        sheet_ids = {}
        folder = Path(sheets[0]).parent
        require(folder.name == sch['name'], '原理图目录身份不匹配')
        if implicit:
            require(len(sheets) > 1 and folder.parent == Path('sch')
                    and board.pcb['DOCHEAD', None].get('editVersion') == '4.1.128',
                    '无法核实无格式标记的工程目录')
        for sheet in sheets:
            ids = set(_document_ids(verified(sheet), 'SCH_PAGE'))
            require(len(ids) == 1 and Path(sheet).parent == folder, '图页身份或目录不唯一')
            uid, = ids
            page = pages.get(uid)
            require(uid and isinstance(page, dict) and page['uuid'] == uid
                    and page['schematic_uuid'] == sch['uuid'] and page['title'] == Path(sheet).stem,
                    '原理图与页身份不匹配')
            sheet_ids[sheet] = uid
        require(set(sheet_ids.values()) == set(pages), '原理图页身份重复或缺失')
        configs = [name for name in files if name.lower().endswith('.ecfg')]
        if implicit:
            require(configs, '缺少原理图配置，无法确认目录工程')
        if configs:
            require(len(configs) == 1 and Path(configs[0]).parent == folder,
                    '原理图配置不唯一或不在图页目录内')
            _check_schematic(verified(configs[0]), sch)
        inventory = board.inventory()
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        raise ValueError(f'工程结构无效或缺少必要字段，检查 {error}') from error
    require(files == snapshot(root), '读取期间工程文件已变化，请重新绑定')
    plan = dict(root=str(root), project=project.name, pcb=pcb, files=files,
                pcbId=design['uuid'], sheetId=next(iter(pages)) if len(pages) == 1 else None,
                excludedPanelCount=sum(name.lower().endswith('.epan2') for name in files))
    if len(pages) > 1:
        plan['sheetIds'] = sheet_ids
        # The editor's last active page is not proof of page membership.
        plan['defaultSheetUnresolved'] = 'default_sheet' in doc and doc['default_sheet'] not in pages
    plan_id = sha256(json.dumps(plan, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return dict(plan, planId=plan_id, boardId=board_id['uuid'], schematicId=sch['uuid'],
                schematicSource='profile_and_config' if configs else 'profile_only',
                observedAt=datetime.now(timezone.utc).isoformat(), readerVersion=1,
                projectSha256=project_fingerprint(files), pcbSha256=board.digest), inventory, board


def observation_inventory(project):
    return observation_snapshot(project, geometry_only=True)[:2]
