"""Native copy, verification, independent reopen and evidence for BoardKit MCP."""
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
import re
from shutil import copyfile
import subprocess
import sys
from tempfile import mkdtemp

from . import desk_workspace as work
from . import native
from .delivery import bill, check_rules, verify_pads
from .design import require
from .mcp_repairs import check_saved_geometry, validate_repairs
from .mcp_verification import (EVIDENCE, REPAIR_EVIDENCE, _load, _summary, project_fingerprint,
                               stamp_report_fingerprints)


class CopyFailed(RuntimeError):
    """Associate failures with this exact operation, even with concurrent clients."""
    def __init__(self, job, cause):
        super().__init__(str(cause)[:300])
        self.folder, self.log = job.folder, job.log


def output_folder(workspace, version):
    """A version is one new job under the fixed workspace, never an arbitrary path."""
    require(workspace.is_dir() and workspace.resolve(strict=True) == workspace,
            '工作区已改变，请重新选择')
    require(not any(p.suffix.lower() == '.eprj3' for p in workspace.iterdir()),
            '请选择工程上级工作区，不能把副本写进原工程。')
    if not version:
        return None
    require(re.fullmatch(r'[\w-]{1,48}', version), '版本名限 1 至 48 个字母、数字、中文、下划线或连字符')
    folder = workspace / ('boardkit-' + version)
    require(not folder.exists() and not folder.is_symlink() and not folder.is_junction(),
            '版本目录已存在，请另选版本名。')
    return folder


class McpScratchProject(native.ScratchProject):
    """Keep MCP copies inside the caller's fixed workspace and stdout on stdio protocol stderr."""
    def __init__(self, name, *, parent, version=''):
        selected = output_folder(parent, version)
        if selected is None:
            selected = Path(mkdtemp(dir=parent, prefix='boardkit-'))
        else:
            selected.mkdir()
        require(selected.resolve(strict=True) == selected, '副本目录已变化')
        self.folder = selected
        self.root = self.folder / name
        self.project = self.root / (name + '.eprj3')
        self.log = dict(passed=False, stages=[], sessionIds=[])
        self.ids = {}

    def stage(self, phase, out=None, project=None, **args):
        out = out or self.folder
        require(not (out / (phase + '-session.json')).exists(), '同一次任务禁止重复执行 ' + phase)
        print(self.folder.name, phase, flush=True, file=sys.stderr)
        self.log.update(current=phase)
        native.save(self.folder / 'run.json', self.log)
        with redirect_stdout(sys.stderr):
            result = native.CLI['run_stage'](out, project or self.project, native.HERE / 'mcp_editor.js',
                                             phase, dict(self.ids, **args), ready_timeout=40)
        session, = native.load(out / (phase + '-session.json'))['sessions']
        require(session.get('closed') is True, '会话未关闭')
        require(isinstance(session.get('sessionId'), str) and session['sessionId'], '缺少会话编号')
        self.log['sessionIds'].append(session['sessionId'])
        self.log['stages'].append(phase)
        native.save(self.folder / 'run.json', self.log)
        return result


def _component_map(data):
    parts = {}
    for item in data['components'].values():
        props = item['props']
        ref = props['Designator']
        require(ref and ref not in parts, '导出网表位号为空或重复')
        pins = {k: v['net'] for k, v in item['pinInfoMap'].items()}
        if pins.get('') == '':
            del pins['']  # An unnumbered, netless mechanical tab has no schematic terminal.
        parts[ref] = dict(mpn=props['Manufacturer Part'], code=props.get('Supplier Part') or '',
                          footprint=props['FootprintName'], pins=pins)
    return parts


def compare_exports(folder, report, board):
    """Check every exported terminal, including repeated physical pad numbers."""
    parts = bill(folder / 'BOM.csv')
    sch = _component_map(_load(folder / 'sch.json'))
    pcb = _component_map(_load(folder / 'pcb.json'))
    require(sch == pcb and sch.keys() == parts.keys() == board.parts.keys(),
            '原理图、PCB 逐脚网表或 BOM 位号不一致')
    checks = verify_pads(board, report['all'])
    for ref, row in sch.items():
        item = parts[ref]
        require((row['mpn'], row['code'], row['footprint']) ==
                (item['Manufacturer Part'], item['Supplier Part'], item['Footprint']),
                'BOM 料号或封装不一致 ' + ref)
        observed = report['all'][ref]
        require(row['footprint'] == observed['footprint'] and row['code'] == (observed.get('code') or ''),
                '原生器件封装或料号不一致 ' + ref)
        pads = [p for p in board.pads(board.parts[ref]) if p[0] or p[1]]
        require(set(row['pins']) == {no for no, *_ in pads} and
                all(row['pins'][no] == net for no, net, *_ in pads),
                '保存的 PCB 脚号或网络不一致 ' + ref)
    checks.update(bom=len(parts), logicalPins=sum(len(row['pins']) for row in sch.values()),
                  netlistMatch=True, bomMatch=True,
                  missingSupplierCodes=sum(not r['code'] for r in sch.values()))
    return checks, (sch, parts)


def _copy_inputs(job, project, plan):
    for name in plan['files']:
        source = project.parent / name
        require(source.resolve() == source and source.is_relative_to(project.parent),
                '工程文件已被替换或超出源工程')
        target = job.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
    job.project = job.root / plan['project']
    copied, _ = work.project_inventory(job.project)
    require(plan['files'] == copied['files'] == work.snapshot(project.parent),
            '复制期间工程发生变化，停止操作')
    job.pair()
    require(job.pcb == job.root / copied['pcb'] and job.ids['sheetId'] == plan['sheetId'],
            '复制后工程配对改变')


def _preflight(project, workspace, repairs, expected_files, *, allow_project_repair=False):
    require(project.resolve() == project and project.is_relative_to(workspace)
            and project.parent != workspace, '必须以 --workspace 绑定包含工程的上级目录，副本不能写入源工程')
    plan, _ = work.project_inventory(project)
    if expected_files is not None:
        require(plan['files'] == expected_files, '源工程已变化，请重新绑定并核对报告')
    board = work.read_board(work.stable_read(project.parent / plan['pcb']))
    require(board.digest == plan['files'][plan['pcb']], '读取期间 PCB 已变化')
    if repairs is None:
        return plan, board, None, None
    source = project.parent.parent
    if allow_project_repair:
        require(project.parent != workspace and project.parent.is_relative_to(workspace),
                '局部改版必须绑定工作区内的工程子目录')
        data = None
    else:
        require(workspace == native.RUNS.resolve() and source.parent == workspace
                and re.fullmatch(r'boardkit-[a-z0-9_-]{4,64}', source.name)
                and project == source / 'BanyuDesign' / 'BanyuDesign.eprj3',
                '接续只支持本机失败任务的 BanyuDesign 工程')
        record = _load(source / 'run.json')
        require(record.get('passed') is False, '只能接续明确失败的 BoardKit 工程')
        if record.get('projectSha256'):
            require(record['projectSha256'] == project_fingerprint(plan['files']),
                    '源工程与上次运行记录指纹不一致')
        if (source / 'verify.json').exists():
            summary = _summary(_load(source / 'verify.json'), plan)
            require(summary['status'] != 'stale', '失败报告已过期，请先重新复验')
        design = source / 'resolved-design.json'
        if not design.exists():
            design = source / 'design.json'
        if not design.exists() and record.get('schema') == 'banyu.verify.v1':
            data = None  # Standalone EPROs verified by this service have no BoardKit design spec.
        else:
            data = _load(design)
    nets = {net for _, net in board.nets.values() if net}
    return plan, board, validate_repairs(repairs, nets, board.edge, board=board), data


def _verify(job, before, repair):
    # Both sessions run strict ERC + DRC. Only the first is allowed to save.
    first = job.stage('verify', models=False, saveAfterChecks=True)
    current, _ = work.project_inventory(job.project)
    job.log['projectSha256'] = project_fingerprint(current['files'])
    job.log['pcbSha256'] = current['files'][current['pcb']]
    job.log['current'] = 'geometry'
    board = work.read_board(work.stable_read(job.pcb))
    require(board.digest == job.log['pcbSha256'], '复验期间 PCB 已变化')
    job.log['geometry'] = check_saved_geometry(before, board, repair or dict(lines=[], vias=[]))
    second_dir = job.folder / 'reopened'
    second_dir.mkdir()
    second = job.stage('reopen', out=second_dir)
    job.log['current'] = 'compare'
    saved, _ = work.project_inventory(job.project)
    require(saved['files'] == current['files'], '独立重开改变了已保存的工程文件')
    reports = [(job.folder, 'verify', first), (second_dir, 'reopen', second)]
    results = []
    exports = []
    for folder, phase, report in reports:
        checked = _summary(report, saved)
        try:
            check_rules(report)
            rules_ok = True
        except ValueError:
            rules_ok = False
        checks, facts = compare_exports(folder, report, board)
        exports.append(facts)
        results.append(dict(phase=phase, passed=rules_ok, erc=checked['ercCount'],
                            strictDrc=checked['drcTotal'], checkedAt=checked['checkedAt'],
                            groups={g['name']: g['count'] for g in checked['drcGroups']}, **checks))
    require(exports[0] == exports[1], '重开后 BOM 或逐脚网表发生变化')
    require(len(job.log['sessionIds']) == len(set(job.log['sessionIds'])), '重开未建立独立会话')
    job.log.update(checks=results[-1], rounds=results, reopened=True)
    passed = all(r['passed'] for r in results)
    # The root report is the original first round. The second one remains independently inspectable.
    for folder, phase, report in reports:
        stamp_report_fingerprints(folder / (phase + '.json'), saved)
    files = EVIDENCE | REPAIR_EVIDENCE if repair else EVIDENCE
    job.log['evidence'] = {name: sha256((job.folder / name).read_bytes()).hexdigest()
                           for name in sorted(files)}
    return passed


def run_copy(project, workspace, *, repairs=None, expected_files=None, version='',
              allow_project_repair=False):
    """Preflight before allocating a copy. Never run the editor on the source."""
    project, workspace = Path(project).absolute(), Path(workspace).absolute()
    require(workspace.resolve(strict=True) == workspace, '工作区已变化')
    plan, before, repair, data = _preflight(project, workspace, repairs, expected_files,
                                             allow_project_repair=allow_project_repair)
    job = McpScratchProject(project.parent.name, parent=workspace, version=version)
    job.log.update(schema='banyu.verify.v1', current='copy', sessionIds=[],
                   sourceProjectSha256=project_fingerprint(plan['files']),
                   sourcePcbSha256=before.digest, fabricationApproved=False,
                   sourceProject=project.relative_to(workspace).as_posix(), version=job.folder.name)
    if repair:
        job.log.update(repair=dict(lines=len(repair['lines']), vias=len(repair['vias']),
                                   replaced=1 if 'originalLine' in repair else 0))
        if allow_project_repair:
            job.log['changeType'] = 'localized_project_revision'
            job.log['sourceProject'] = project.relative_to(workspace).as_posix()
        else:
            job.log['resumedFrom'] = project.parent.parent.name
    try:
        native.save(job.folder / 'run.json', job.log)
        _copy_inputs(job, project, plan)
        if repair:
            if data is not None:
                native.save(job.folder / 'design.json', data)
            native.save(job.folder / 'repair.json', repairs)
            job.stage('resume', **repair)
        ok = _verify(job, before, repair)
        require(work.snapshot(project.parent) == plan['files'], '操作期间源工程发生变化，结果无效')
        job.log.update(passed=ok, current='verified' if ok else 'blocked', sourceUnchanged=True)
        native.save(job.folder / 'run.json', job.log)
        return job.folder, job.log
    except Exception as error:
        category = 'TimeoutError' if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)) else type(error).__name__
        job.log.update(passed=False, errorType=category, error=str(error)[:400])
        try:
            native.save(job.folder / 'run.json', job.log)
        except OSError:
            pass
        raise CopyFailed(job, error) from error
