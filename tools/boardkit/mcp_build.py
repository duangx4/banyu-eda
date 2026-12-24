"""MCP host for BoardKit designs. A preview is held in memory until explicitly consumed."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import sys
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from . import native, desk_workspace as work
from .delivery import bill, check_resistors, compare_copper, netlist
from .design import analyze, connections, require, sheet, validate
from .mcp_native import CopyFailed, McpScratchProject, _verify, output_folder
from .mcp_reference import check_constraints
from .mcp_verification import inspect_report, project_fingerprint


FIELDS = {'name', 'title', 'size', 'ground', 'parts', 'devices', 'sections', 'pinNames',
          'rails', 'limits', 'led', 'widths', 'priority', 'legends', 'refs', 'keepouts',
          'clearance', 'via', 'drill', 'manufacturers', 'terminalMarks', 'breakouts'}


def _design(raw):
    encoded = json.dumps(raw, ensure_ascii=False, allow_nan=False)
    require(len(encoded) <= 160000, '设计数据过大')
    data = json.loads(encoded)
    require({'name', 'size', 'ground', 'parts'} <= data.keys() <= FIELDS, '请核对设计字段')
    name = data['name']
    require(isinstance(name, str) and not Path(name).is_reserved(), '工程名不可用')
    data.setdefault('title', name)
    require(isinstance(data['title'], str) and data['title'].isprintable()
            and 0 < len(data['title']) <= 160, '图纸标题无效')
    parts = data['parts']
    require(isinstance(parts, dict) and 2 <= len(parts) <= 150, '请提供 2 至 150 件器件')
    if 'devices' not in data:
        # Compact input uses actual library numbers, not a preselected MCU or circuit.
        data['devices'] = {}
        for ref, row in parts.items():
            code, mpn, footprint, pins, x, y, angle, *label = row
            require(len(label) <= 1, '器件字段过多 ' + ref)
            data['devices'][ref] = [code, mpn, footprint, label[0] if label else mpn]
            parts[ref] = [ref, pins, x, y, angle]
    for row in data['devices'].values():
        require(isinstance(row, list) and 4 <= len(row) <= 5 and
                all(isinstance(s, str) and 0 < len(s) <= 128 and s.isprintable() for s in row),
                '物料需要准确料号、型号、封装与显示名')
    for ref, (_, _, x, y, angle) in parts.items():
        require(all(type(v) in (float, int) for v in (x, y, angle)), '坐标或角度无效 ' + ref)
    pins = connections(data)
    require(all(len(row) <= 256 for row in pins.values()), '单器件超过 256 脚')
    if 'sections' not in data:
        groups, small = {}, []
        for ref, row in pins.items():
            if len(row) > 8:
                groups[ref] = [ref]
            else:
                small.append(ref)
        for i in range(0, len(small), 9):
            groups[f'PARTS / {i//9 + 1}'] = small[i:i+9]
        data['sections'] = groups
    require(.17 <= data.get('clearance', .19) <= 1 and
            .25 <= data.get('drill', .3) <= data.get('via', .6) - .22 <= 1, '线距或孔径无效')
    validate(data)
    sheet(data)
    return data


def prepare(workspace, requirement, design, version, sources):
    require(requirement.strip() and len(requirement) <= 2000, '请先说明用途和交付目标')
    require(version, '请明确新版本名')
    dest = output_folder(workspace, version)
    data = _design(design)
    check_constraints(data, sources)
    pins = connections(data)
    analysis = analyze(data)
    draft = dict(requirement=requirement.strip(), version=version, design=data, sources=sources)
    plan = uuid4().hex
    return dict(planId=plan, draft=draft), dict(
        status='preview', requirement=draft['requirement'], planId=plan, destination=str(dest),
        name=data['name'], sizeMm=data['size'], parts=len(pins), ground=data['ground'],
        nets=sorted({n for row in pins.values() for n in row.values() if n}),
        analysis=analysis, references=sources, requiresConfirmation=True, fabricationApproved=False,
        message='预览未写入。请核对设计和新目录，确认后才调用嘉立创 CLI 建板、查库并独立重开复验。')


def _check_design(job, route):
    data = job.data
    board = work.read_board(work.stable_read(job.pcb))
    require(board.digest == job.log['pcbSha256'], '交付前 PCB 已变化')
    require([round(v, 4) for v in board.edge.bounds] == [0, 0, *data['size']], '板框尺寸不符')
    for ref, (_, _, x, y, angle) in data['parts'].items():
        part = board.parts[ref]
        require(abs(part['xMm']-x) < .0001 and abs(part['yMm']-y) < .0001 and
                abs((part['angle']-angle+180) % 360-180) < .0001, '保存的布局不符 ' + ref)
    compare_copper(board, route)
    for root, phase in [(job.folder, 'verify'), (job.folder/'reopened', 'reopen')]:
        for side in ('sch', 'pcb'):
            netlist(root/(side+'.json'), job.spec)
        check_resistors(data, bill(root/'BOM.csv'))
        fills = native.load(root/(phase+'.json'))['fills']
        require(sorted(layer for _, layer, _ in fills) == [1, 2] and
                all(net == data['ground'] and count > 0 for net, _, count in fills), '双面地铜不完整')


class BuildJob(McpScratchProject, native.Job):
    """Use native schematic/placement helpers with MCP-owned paths, editor and sessions."""
    def __init__(self, workspace, draft):
        self.allow_advisories = False
        self.data = draft['design']
        self.spec = sheet(self.data)
        super().__init__(self.data['name'], parent=workspace, version=draft['version'])
        self.log.update(schema='banyu.verify.v1', operation='create', current='prepare',
                        version=self.folder.name, requirement=draft['requirement'],
                        references=draft['sources'], fabricationApproved=False)

    def construct(self):
        native.save(self.folder/'design.json', self.data)
        self.log['designSha256'] = sha256((self.folder/'design.json').read_bytes()).hexdigest()
        self.new()
        self.schematic()
        placed = self.place()
        self.log['current'] = 'routing'
        native.save(self.folder/'run.json', self.log)
        # On Windows, importing scipy.linalg during Numba initialization can stall
        # while the MCP transport has an outstanding blocking stdin read.
        worker = Path(__file__).with_name('mcp_route_worker.py')
        proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', worker],
                              input=json.dumps([self.data, placed['all']]), capture_output=True,
                              encoding='utf8', errors='replace', timeout=240,
                              env=dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1'))
        if proc.returncode:
            (self.folder/'routing-error.txt').write_text(proc.stderr[-8192:], encoding='utf8')
            raise RuntimeError('布线失败 ' + (proc.stderr.strip().splitlines() or ['无详细诊断'])[-1][:250])
        route, self.log['routingReview'] = json.loads(proc.stdout)
        native.save(self.folder/'routing.json', route)
        self.stage('copper', **route)
        self.log['current'] = 'format'
        self.log['format'] = {p.name: native.normalize(p) for p in (self.page, self.pcb)}
        before = work.read_board(work.stable_read(self.pcb))
        ok = _verify(self, before, None)
        self.log['current'] = 'design_match'
        _check_design(self, route)
        self.log.update(passed=ok, current='verified' if ok else 'blocked', designMatched=True)
        native.save(self.folder/'run.json', self.log)


def create_board(workspace, draft):
    require(not os.getenv('BANYU_PREVIEW_ONLY'), '当前环境禁止写入工程')
    job = BuildJob(workspace, draft)
    try:
        with redirect_stdout(sys.stderr):
            job.construct()
        result = delivery(job.project, workspace, job.log)
        result.update(operation='create', designMatched=True, references=draft['sources'])
        return result
    except Exception as error:
        job.log.update(passed=False, errorType=type(error).__name__, error=str(error)[:400])
        try:
            native.save(job.folder/'run.json', job.log)
        except OSError:
            pass
        raise CopyFailed(job, error) from error


def delivery(project, workspace, log):
    """Pack only verified native files and BOM, never logs, references or credentials."""
    folder = project.parent.parent
    plan, _ = work.project_inventory(project)
    report = inspect_report(project, workspace, plan)
    status = report['status']
    result = dict(status=status, project=str(project), runPath=str(folder/'run.json'),
                  projectSha256=project_fingerprint(plan['files']), pcbSha256=plan['files'][plan['pcb']],
                  version=folder.name, geometry=log['geometry'], rounds=log['rounds'],
                  verification=report, bindingUnchanged=True, fabricationApproved=False)
    if status != 'passed' or log.get('passed') is not True:
        if status == 'passed':
            result['status'] = 'unverified'
        result.update(failureStage='verification', attemptedCopy=str(folder))
        return result
    require(result['projectSha256'] == log['projectSha256'], '交付前工程已变化')
    log['current'] = 'package'
    files = {f'{project.parent.name}/{name}': digest for name, digest in plan['files'].items()}
    files['BOM.csv'] = log['evidence']['BOM.csv']
    manifest = dict(version=folder.name, operation=log.get('operation', 'copy'),
                    projectSha256=result['projectSha256'], pcbSha256=result['pcbSha256'],
                    sourceProjectSha256=log.get('sourceProjectSha256'), designSha256=log.get('designSha256'),
                    files=files, rounds=log['rounds'], fabricationApproved=False)
    archive = folder/'review.zip'
    with ZipFile(archive, 'x', ZIP_DEFLATED) as z:
        for name, digest in files.items():
            path = folder/name
            require(path.resolve(strict=True) == path, '交付文件路径已变化')
            raw = path.read_bytes()
            require(sha256(raw).hexdigest() == digest, '交付文件摘要已变化')
            z.writestr(name, raw)
        z.writestr('review.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    with ZipFile(archive) as z:
        require(all(sha256(z.read(name)).hexdigest() == digest for name, digest in files.items()),
                '评审包内容不一致')
    result.update(bomPath=str(folder/'BOM.csv'), archive=str(archive),
                  archiveSha256=sha256(archive.read_bytes()).hexdigest())
    log.update(current='verified', archiveSha256=result['archiveSha256'])
    native.save(folder/'run.json', log)
    return result
