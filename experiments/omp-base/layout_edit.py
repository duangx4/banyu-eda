'''Copy-only placement and independent EasyEDA revalidation for a folder project.'''
from hashlib import sha256
from math import hypot
from pathlib import Path
import runpy
from shutil import copyfile

from pcb_layout import Layout, MIL
from review import ROOT, read_json

EDITOR = Path(__file__).with_name('layout_editor.js')


def snapshot(root):
    files = {}
    for path in root.rglob('*'):
        if path.is_symlink() or path.is_junction():
            raise ValueError('工程含链接，不能安全复制')
        if path.is_file() and path.suffix.lower() in ('.eprj3', '.epcb2', '.esch2', '.ecfg', '.epan2'):
            files[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
    return files


def proposal(path, board, ref, target):
    if path.parent.name.lower() != 'pcb':
        raise ValueError('写入需要完整的 .eprj3 目录工程')
    root = path.parents[1]
    files = snapshot(root)
    project, = [name for name in files if name.endswith('.eprj3')]
    pcb, = [name for name in files if name.endswith('.epcb2')]
    sheet, = [name for name in files if name.endswith('.esch2')]
    doc = read_json(root/project)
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
    labels = [r['layerId'] for (kind, _), r in board.pcb.items() if kind == 'STRING' and r['text'] == ref]
    return dict(root=str(root), project=project, pcb=pcb, files=files, pcbId=design['uuid'], sheetId=page['uuid'],
                ref=ref, before=board.parts[ref], target=target, independentLabelLayers=sorted(labels))


def verify_pads(board, actual):
    if board.parts.keys() != actual.keys():
        raise ValueError('编辑器位号集合改变')
    count, worst = 0, 0.
    for ref, part in board.parts.items():
        row = actual[ref]
        if (row['id'] != part['id'] or hypot(row['x']*MIL-part['xMm'], -row['y']*MIL-part['yMm']) > .00001
                or abs((row['a']-part['angle']+180) % 360-180) > .00001):
            raise ValueError('编辑器器件身份或位置不符 ' + ref)
        # The editor rounds pin coordinates to 0.1 mil. Consume each physical pad once.
        remaining = list(row['pads'])
        for pin, net, _, shape in board.pads(part):
            point = shape.centroid
            distance, index = min(((hypot(x*MIL-point.x, -y*MIL-point.y), i)
                                   for i, (n, signal, x, y, *_) in enumerate(remaining)
                                   if (str(n), signal) == (pin, net)), default=(float('inf'), None))
            if distance > .002:
                raise ValueError(f'编辑器焊盘中心或网络不符 {ref}.{pin}')
            remaining.pop(index)
            worst = max(worst, distance)
            count += 1
        if remaining:
            raise ValueError('编辑器出现额外焊盘 ' + ref)
    return dict(components=len(actual), pads=count, maxPadErrorMm=round(worst, 6))


def verify_geometry(before, after, plan):
    target = plan['target']
    part = after.parts[plan['ref']]
    if (before.pcb.keys() != after.pcb.keys() or before.footprints != after.footprints or
            abs((part['angle']-target['angle']+180) % 360-180) > .00001 or
            hypot(part['xMm']-target['xMm'], part['yMm']-target['yMm']) > .00001 or
            part == plan['before']):
        raise ValueError('目标位置、封装或图元集合不符')
    for (kind, ident), old in before.pcb.items():
        new = after.pcb[kind, ident]
        if old == new:
            continue
        allowed = set()
        if kind == 'DOCHEAD':
            allowed = {'client', 'version', 'updateTime', 'user', 'editVersion'}
        elif kind == 'POURED':
            allowed = {'pourFill'}
        elif ((kind == 'COMPONENT' and ident == target['id']) or
              (kind == 'ATTR' and old['parentId'] == target['id'])):
            allowed = {'x', 'y', 'angle'}
        if old.keys() != new.keys() or any(old[k] != new[k] for k in old.keys()-allowed):
            raise ValueError(f'意外改变图元 {kind} {ident}')
    result = before.impact(plan['ref'], part)
    if result['lostContacts'] or result['conflicts']:
        raise ValueError('保存后焊盘冲突或原接触丢失')
    if result['spacing']['status']!='clear':
        raise ValueError('保存后未通过封装间距检查')
    return result['spacing']


def verify_stage(folder, phase, plan, board, data):
    session, = read_json(folder/(phase+'-session.json'))['sessions']
    drc = data['detailed']
    if (session['closed'] is not True or data['pcbId'] != plan['pcbId'] or data['sheetId'] != plan['sheetId']
            or data['erc'] != [] or data['errors'] != [] or drc['state'] != 'passed' or drc['totalCount'] != 0
            or drc['failedItems'] != 0 or drc['violations'] != [] or len(drc['groups']) != 8
            or len({g['name'] for g in drc['groups']}) != 8
            or any(g['count'] != 0 for g in drc['groups'])):
        raise ValueError('会话、工程身份、ERC 或严格 DRC 未通过 ' + phase)
    return dict(verify_pads(board, data['all']), erc=0, strictDrc=0, groups=len(drc['groups']))


def execute(folder, plan, report):
    root = Path(plan['root'])
    if folder.resolve().is_relative_to(root):
        raise ValueError('副本不能写入源工程内部')
    folder.mkdir()
    dest = folder/root.name
    if snapshot(root) != plan['files']:
        raise ValueError('原工程已变化')
    for name in plan['files']:
        output = dest/name
        output.parent.mkdir(parents=True, exist_ok=True)
        copyfile(root/name, output)
    if snapshot(dest) != plan['files']:
        raise ValueError('副本与源工程不符')
    native = dest/plan['pcb']
    before = Layout(native)
    run = runpy.run_path(str(ROOT/'practice/555-native/cli.py'))['run_stage']
    args = {k: plan[k] for k in ('ref', 'before', 'target', 'pcbId', 'sheetId')}
    for phase in ('place', 'reopen'):
        report.update(stage=phase)
        data = run(folder, dest/plan['project'], EDITOR, phase, args)
        after = Layout(native)
        spacing = verify_geometry(before, after, plan)
        report[phase] = dict(verify_stage(folder, phase, plan, after, data),spacing=spacing)
        files = snapshot(dest)
        if phase == 'place':
            saved = files
        elif saved != files:
            raise ValueError('副本重开时发生变化')
    if (files.keys() != plan['files'].keys() or any(files[k] != value for k, value in plan['files'].items()
            if k not in (plan['pcb'], plan['project'])) or
            (folder/'place.csv').read_bytes() != (folder/'reopen.csv').read_bytes()):
        raise ValueError('原理图、关联文件或 BOM 改变')
    report.update(stage='verified', passed=True, pcbSha256=after.digest, project=str(dest/plan['project']),
                  bomMatched=True, assembly='需人工复核独立装配图层、丝印与实物配合',
                  independentLabelLayers=plan['independentLabelLayers'])
