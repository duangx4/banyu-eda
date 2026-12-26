"""Check a portable CLI evidence bundle. Never run an editor or approve a board."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import re

from ..core.values import require
from ..review.changes import compare_copy
from ..schematic.exports import compare_exports
from ..workspace.project import checked_path, observation_snapshot, stable_read
from .reports import _load, _summary

SCHEMA = 'banyu.delivery.v1'
PHASES = ('first', 'reopen')
IDENTITY = ('boardId', 'pcbId', 'schematicId', 'sheetId')
COMMON = ('runId', 'cliVersion', 'operation', 'projectSha256', 'pcbSha256', 'identity')
FILES = {'README.md', 'spec.json', 'changes.json', 'reports/review.md', 'reports/BOM.csv'} | {
    f'checks/{phase}/{name}' for phase in PHASES
    for name in ('session.json', 'report.json', 'sch.json', 'pcb.json', 'BOM.csv')
}
TRACK = 'reports/width.track-cross.json'
LIMIT = 32 * 1024**2


def _relative(root, name):
    require(isinstance(name, str) and name and ':' not in name and '\\' not in name
            and not Path(name).anchor and all(part not in ('', '.', '..') and part == part.rstrip(' .')
                                             for part in name.split('/')), '需要工作区内相对路径')
    path = checked_path(root / name)
    require(path.is_relative_to(root), '路径超出工作区')
    return path


def _digest(path):
    path = checked_path(path)
    require(path.is_file() and 0 < path.stat().st_size <= LIMIT, '证据为空或过大')
    return sha256(stable_read(path)).hexdigest()


def evidence(folder):
    names = FILES.copy()
    if (checked_path(folder / 'reports') / Path(TRACK).name).exists():
        names.add(TRACK)
    hashes = {}
    for key in sorted(names):
        try:
            hashes[key] = _digest(folder / key)
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError('证据缺失或无法安全读取 ' + key) from error
    return hashes


def build_manifest(folder):
    """Collect existing records only. Never generate checks or overwrite a manifest."""
    hashes = evidence(folder)
    first = _load(folder / 'checks/first/session.json')
    record = {key: first[key] for key in COMMON}
    require(hashes == evidence(folder), '整理时证据发生变化')
    return dict(schema=SCHEMA, **record, evidence=hashes)


def _check_header(doc, plan):
    require(set(doc) == {'schema', 'evidence', *COMMON} and doc['schema'] == SCHEMA, '清单字段或版本不符')
    for key in ('cliVersion', 'runId'):
        require(isinstance(doc[key], str) and 0 < len(doc[key].strip()) <= 128, '缺少运行号或 CLI 版本')
    require(doc['operation'] in ('create', 'revise'), '任务类别不符')
    require(doc['identity'] == {key: plan[key] for key in IDENTITY}, '文档身份不符')
    require(isinstance(doc['evidence'], dict), '缺少文件摘要表')


def _round(folder, phase, doc, plan, board, result):
    path = folder / 'checks' / phase
    session = _load(path / 'session.json')
    require(all(session[k] == doc[k] for k in COMMON) and session['phase'] == phase, '会话与清单不符')
    sid = session['sessionId']
    require(isinstance(sid, str) and sid.strip() == sid and 0 < len(sid) <= 128, '会话标识无效')
    start, end = session['startedAt'], session['closedAt']
    require(type(start) is type(end) is int and 0 < start < end, '会话时间无效')
    require(session['outcome'] == 'completed' and session['errors'] == [] and session['skipped'] == []
            and session['action'] == ('save_readback' if phase == 'first' else 'open_readback'),
            '执行中断、失败或缺少保存/重开读回')
    report = _load(path / 'report.json')
    require(all(report[key] == session[key] for key in ('runId', 'phase', 'sessionId', 'projectSha256', 'pcbSha256')),
            '报告与会话或工程不符')
    require(report['detailed']['skippedItems'] == [] and report.get('passed', True) is True
            and not report.get('error'), '报告有漏检或执行失败')
    summary = _summary(report, plan)
    summary['sessionId'] = sid
    summary['startedAt'] = start
    summary['closedAt'] = end
    result['rounds'][phase] = summary
    require(start <= summary['checkedAt'] <= end, '检查时间超出会话')
    require(summary['status'] == 'passed',
            'ERC、严格 DRC 八组或执行完整性不符')
    checks, exports = compare_exports(path, report, board, check_properties=True)
    summary['exports'] = checks
    return sid, start, end, exports


def _check_design(spec, exports, board):
    sch, bom = exports
    expected = spec['parts']
    require(sch.keys() == expected.keys(), '规格位号集合与导出不一致')
    attrs = {}
    for (kind, _), attr in board.pcb.items():
        if kind == 'ATTR' and attr['key'] in ('Value', 'Manufacturer', 'Manufacturer Part', 'Supplier Part'):
            key = attr['parentId'], attr['key']
            require(key not in attrs, '保存版器件属性重复')
            attrs[key] = attr['value']
    for ref, row in sch.items():
        item = expected[ref]
        require(row['pins'] == item['pins'], '规格脚号或网络不一致 ' + ref)
        require(bom[ref] == item['bom'], '规格参数、封装或料号不一致 ' + ref)
        require(board.describe(board.parts[ref])['footprint'] == row['footprint'], '保存版封装不一致 ' + ref)
        for key, value in bom[ref].items():
            stored = attrs.get((board.parts[ref]['id'], key))
            if stored not in (None, ''):
                require(stored == value, '保存版参数或料号不一致 ' + ref + ' ' + key)
        require(row['mpn'].strip() and row['code'].strip(), '缺少料号 ' + ref)
    require(spec['confirmed'] is True and isinstance(spec['request'], str) and spec['request'].strip(),
            '缺少已确认的需求')


def _check_scope(bound, folder, spec, doc, result):
    change = _load(folder / 'changes.json')
    require(change['projectSha256'] == doc['projectSha256'] and change['unresolvedFiles'] == [],
            '变更记录版本不符或存在未解释差异')
    if doc['operation'] == 'create':
        require(spec['baseline'] is spec['baseProjectSha256'] is None and change['baseProjectSha256'] is None and
                spec['allowed'] == change['changes'] == [], '新建任务不得套用改版记录')
        result['scope'] = 'design_exports_only'
        return
    digest = change['baseProjectSha256']
    require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest)
            and digest != doc['projectSha256'] and spec['baseProjectSha256'] == digest, '原版指纹无效或未实际落盘')
    if spec['baseline'] is None:
        result.update(status='unverified', scope='missing_baseline', message='缺少原版，未重算差异。')
        return
    base = _relative(folder, spec['baseline'])
    require(base.is_dir() and not base.is_relative_to(bound.project.parent)
            and not bound.project.parent.is_relative_to(base), '需要独立原版目录')
    diff = compare_copy(bound, base.relative_to(bound.root).as_posix())
    require(diff['status'] == 'available' and diff['baseProjectSha256'] == digest
            and diff['projectSha256'] == doc['projectSha256'], '原版或候选指纹不符')
    require(not diff['truncated'] and not diff['unresolvedFiles'] and diff['count'] > 0, '差异缺失、截断或未解释')
    for rows in (change['changes'], spec['allowed']):
        require(json.dumps(rows, sort_keys=True, allow_nan=False) ==
                json.dumps(diff['changes'], sort_keys=True, allow_nan=False), '实际差异与记录或允许范围不符')
    result['scope'] = 'matched_saved_changes'


def inspect_manifest(bound, name):
    result = dict(status='unavailable', stage='manifest', rounds={}, applied=False,
                  fabricationApproved=False, sourceAuthenticated=False, editable='unknown',
                  polarity='unknown', physical='unknown', scope='unknown')
    try:
        path = _relative(bound.root, name)
        folder = path.parent
        require(path.name == 'manifest.json' and folder / 'project' == bound.project.parent,
                '清单必须与绑定的 project 目录同级')
        signature = _digest(path)
        doc = _load(path)
        plan, _, board = observation_snapshot(bound.project)
        _check_header(doc, plan)
        if any(doc[k] != plan[k] for k in ('projectSha256', 'pcbSha256')):
            return dict(result, status='stale', message='候选工程指纹不符。')
        result.update(stage='evidence', runId=doc['runId'], projectSha256=plan['projectSha256'])
        hashes = evidence(folder)
        if doc['evidence'] != hashes:
            mismatches = [key for key in hashes if hashes[key] != doc['evidence'].get(key)]
            return dict(result, status='stale', mismatches=mismatches, message='交付文件清单或摘要不符。')
        result.update(status='unverified', track='separate_check' if TRACK in doc['evidence'] else 'not_included')
        result['stage'] = 'first'
        first = _round(folder, 'first', doc, plan, board, result)
        result['stage'] = 'reopen'
        second = _round(folder, 'reopen', doc, plan, board, result)
        require(first[0] != second[0] and first[2] < second[1], '未在首轮关闭后独立重开')
        require(first[3] == second[3], '两轮逐脚网表或 BOM 不一致')
        result['stage'] = 'design'
        require(doc['evidence']['reports/BOM.csv'] == doc['evidence']['checks/reopen/BOM.csv'],
                '交付 BOM 与重开导出不一致')
        spec = _load(folder / 'spec.json')
        _check_design(spec, second[3], board)
        result.update(stage='scope', status='consistent')
        _check_scope(bound, folder, spec, doc, result)
        result['stage'] = 'recheck'
        if signature != _digest(path) or doc['evidence'] != evidence(folder):
            return dict(result, status='stale', message='复核期间清单或证据变化。')
        result['stage'] = 'complete'
        return result
    except (OSError, KeyError, AttributeError, TypeError, ArithmeticError, ValueError,
            IndexError, RuntimeError, csv.Error) as error:
        message = str(error)[:200] if type(error) is ValueError else '缺少文件或字段，或不能安全读取。'
        return dict(result, status='unavailable' if result['status'] == 'unavailable' else 'unverified',
                    message=message)
