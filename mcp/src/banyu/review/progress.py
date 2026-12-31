"""Read-only feedback for one saved review, with optional explicit PCB history."""
from collections import Counter
from pathlib import Path

from shapely.errors import ShapelyError

from ..core.values import require
from ..knowledge.checks import FAIL, NA, PASS
from ..verification.reports import inspect_report
from ..workspace import project as work
from .geometry import screen


class Findings:
    """Count the whole stream. Keep object identities only for requested comparisons."""
    def __init__(self, compare=False):
        self.levels = Counter()
        self.pending = Counter()
        self.examples = {}
        self.arc_counts = Counter()
        self.arc_examples = {}
        self.keys = Counter() if compare else None

    def add(self, row):
        level = row['level']
        self.levels[level] += 1
        if row['code'] == 'silk_arc_direction_unknown':
            layer = row['pad']['layer']
            self.arc_counts[layer] += 1
            self.arc_examples.setdefault(layer, row)
        else:
            self.examples.setdefault(level, row)
        if level != 'style':
            kind = '转角' if 'traceIds' in row else '钢网与孔位' if 'viaId' in row else '丝印'
            self.pending[kind] += 1
        if self.keys is None:
            return
        # Cap comparison memory independently of the complete counts.
        # Ignore traversal order, measured overlap and incidental coordinate changes.
        pad = row.get('pad', {})
        texts = tuple(sorted(t for t in (row.get('textId'), row.get('otherTextId')) if t is not None))
        key = (row['code'], level, row.get('net'), row.get('layer', pad.get('layer')),
               tuple(sorted(row.get('traceIds', ()))), row.get('viaId'), texts,
               row.get('silkRef'), tuple(sorted(row.get('silkIds', ()))), pad.get('ref'), pad.get('padId'))
        if len(self.keys) >= 20000 and key not in self.keys:
            self.keys = None
            return
        self.keys[key] += 1


def _totals(keys):
    codes = Counter()
    for key, count in keys.items():
        codes[key[0]] += count
    return dict(total=sum(codes.values()), counts=dict(codes))


def _changes(versions):
    latest, current = versions[-1]
    if versions[-2][0] == latest:
        return dict(status='same_version', message='与上一份 PCB 摘要相同，不计新一轮。')
    previous = versions[-2][1]
    cleared, added = previous - current, current - previous
    state = ('mixed' if added else 'reduced') if cleared else ('increased' if added else 'unchanged')
    result = dict(status=state, previousPcbSha256=versions[-2][0], noLongerDetected=_totals(cleared),
                  stillDetected=_totals(previous & current), newlyDetected=_totals(added),
                  remaining=_totals(current), changeStrategy=False)
    # Missing reports and uncertain geometry alone are not failed repair attempts.
    if (len({digest for digest, _ in versions}) == 3 and not cleared
            and not (versions[0][1] - previous) and any(k[1] == 'style' for k in versions[0][1])):
        result.update(changeStrategy=True, suggestion='连续两次未减少原有几何命中。若仍需优化，保留较好副本，换局部方案再预演，不要重复原改法。')
    return result


def compare_geometry(root, plan, findings, history, coverage):
    """Independently inventory prior copies without moving the active binding."""
    if history is None:
        return dict(status='not_requested')
    try:
        require(isinstance(history, list) and 1 <= len(history) <= 2, '历史目录限一至两份')
        versions, checked = [], []
        for name in history:
            require(isinstance(name, str) and name.strip() and not Path(name).anchor
                    and ':' not in name and '..' not in Path(name).parts, '需要工作区相对目录')
            folder = work.checked_path(root / name)
            require(folder.is_relative_to(root), '超出工作区')
            old, _, board = work.observation_snapshot(work.project_in_folder(folder), geometry_only=True)
            require(all(old.get(k) == plan.get(k) for k in ('pcbId', 'boardId', 'schematicId', 'sheetId', 'sheetIds')),
                    '工程身份不一致')
            checked.append((folder, old['files']))
            digest = old['pcbSha256']
            if digest == plan['pcbSha256']:
                keys = findings.keys
            elif versions and versions[-1][0] == digest:
                keys = versions[-1][1]
            else:
                past = Findings(compare=True)
                prior = screen(board, limit=1, observe=past.add)['coverage']
                require(not prior['glyphMasks']['truncated'], '历史筛查截断')
                keys = past.keys
            versions.append((digest, keys))
        versions.append((plan['pcbSha256'], findings.keys))
        require(not coverage['glyphMasks']['truncated'] and all(k is not None for _, k in versions), '超出比较范围')
        require(all(work.snapshot(folder) == files for folder, files in checked), '历史版本已改变')
        return dict(_changes(versions), pcbVersions=[digest for digest, _ in versions])
    except (ShapelyError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, RuntimeError):
        return dict(status='unavailable', message='仅历史对比不可用。核对工作区相对目录、同一板页身份、保存状态及筛查上限。')


def _geometry_item(report, sample):
    fields = ('viaId', 'textId', 'otherTextId', 'pad', 'silkRef', 'net', 'layer', 'traceIds', 'atMil')
    action = report['advice'][sample['code']]
    if sample['level'] == 'unknown' and 'traceIds' in sample:
        action = '先核实端点是否在同网盘孔内，不能按盘外拐角处理。'
    return dict(source='geometry', target=sample['code'], level=sample['level'], recheck=action,
                example={k: sample[k] for k in fields if k in sample})


def _version_summary(delta):
    if 'remaining' not in delta:
        return delta.get('message', '').rstrip('。')
    gone = delta['noLongerDetected']
    label = '转角' if gone['total'] and set(gone['counts']) <= {'right_angle', 'tight_bend'} else '几何项'
    if delta['status'] == 'unchanged':
        return f"与上一版相比，保存几何命中无变化（{delta['remaining']['total']} 处）"
    return (f"与上一版相比，{gone['total']} 处{label}不再检出，"
            f"原有几何项仍检出 {delta['stillDetected']['total']} 处，新增 {delta['newlyDetected']['total']} 处")


def _native(bound):
    native = inspect_report(bound.project, bound.root, bound.plan)
    state = native['status']
    evidence = dict(status=state, tool='banyu_inspect_verification')
    if state in ('passed', 'failed'):
        evidence.update(ercCount=native['ercCount'], drcTotal=native['drcTotal'],
                        reopenStatus=native.get('reopenStatus'))
    return evidence


def _cam_feedback(cam, record, facts):
    if cam.get('status') != 'partial':
        return
    for side, label in (('top', '顶面'), ('bottom', '底面')):
        row = cam['silk'][side]
        source = 'manufacturingEvidence.silk.' + side
        if 'intersectingWindows' not in row:
            facts.append(label + '丝印未核实')
            continue
        hits = row['intersectingWindows']
        if hits:
            record('mustFix', source=source, target=f'{label}丝印压 {hits} 个开窗',
                   recheck='按 nearest 叠看同面位号、封装线与开窗；局部调整，保持位号可见，重导核对。')
        else:
            facts.append(f"{label} {row['windows']} 个开窗未见面积相交")
        if row['touchingWindows']:
            facts.append(f"{label}另有 {row['touchingWindows']} 个开窗相切")
        if row['boardEdge']['extendsOutside']:
            facts.append(label + '丝印伸出板边，另核裁切与插合')
        for field, target in ((row, '开窗'), (row['exposedPads'], '露铜焊盘')):
            if field.get('positiveBelowScreen'):
                facts.append(f"{label} {field['positiveBelowScreen']} 个{target}正净距低于输入筛线 {field['screenMm']} mm")
    for item in cam['mechanical'].get('connectors', []):
        if item['state'] == FAIL:
            facts.append(f"{item['target']} 定位孔距板边偏离推荐图，复核固定槽及插拔空间")
        slots = item['fixedSlots']
        if slots['status'] == 'geometry_only' and any(any(r['deltaMm']) for r in slots['rows']):
            facts.append(f"{item['target']} 固定槽标称尺寸与推荐图有差异，未判实配")


def _arc_evidence(findings, cam):
    # A clear whole face rules out a window hit, not every other silk issue.
    silk = cam.get('silk', {}) if cam.get('status') == 'partial' else {}
    checked = {}
    for layer, side in ((1, 'top'), (2, 'bottom')):
        face = silk.get(side, {})
        if (findings.arc_counts[layer] and face.get('intersectingWindows') == 0
                and face.get('touchingWindows') == 0 and face.get('windows')):
            checked[layer] = findings.arc_counts[layer]
    return checked


def feedback(report, bound=None, findings=None, history=None):
    """Count checks, not defects. Never roll incomplete coverage into an approval."""
    groups = {name: dict(count=0, examples=[]) for name in ('mustFix', 'needsReview', 'suggestions', 'passed')}
    scope = 'saved_geometry_and_checks' if 'knowledge' in report else report['scope']
    progress = dict(execution='completed', scope=scope, **groups)
    facts = []
    pending_pages = []

    def record(group, count=1, **item):
        bucket = groups[group]
        bucket['count'] += count
        if len(bucket['examples']) < 3:
            bucket['examples'].append(item)

    def check(row, source):
        if row['state'] != NA:
            group = {FAIL: 'mustFix', PASS: 'passed'}.get(row['state'], 'needsReview')
            if row['rule'] == '07' and group == 'needsReview':
                pending_pages.append(row['target'])
            example = dict(source=source, rule=row['rule'], target=row['target'], impact=row['impact'],
                           recheck=row['recheck'])
            if row['rule'] == '07' and row.get('layout', {}).get('issues'):
                example['issues'] = [str(issue)[:120] for issue in row['layout']['issues'][:2]]
            record(group, **example)

    if bound is None:
        check(report['drawing'], 'drawing')
    else:
        delta = compare_geometry(bound.root, bound.plan, findings, history, report['coverage'])
        progress['comparison'] = dict(delta, scope='saved_geometry_only')
        if version := _version_summary(delta):
            facts.append(version)
        evidence = progress['verification'] = _native(bound)
        state = evidence['status']
        native_group = {'passed': 'passed', 'failed': 'mustFix'}.get(state, 'needsReview')
        record(native_group, source='verification', target='同版原生复验', status=state,
               recheck=('查 banyu_inspect_verification 的违规明细及重开结果，整改后复验 ERC 和严格 DRC 均为零，飞线另查。'
                        if state == 'failed' else '核对同版 ERC、严格 DRC、重开、BOM 和逐脚网表证据；飞线另查。'))
        facts.append({'passed': '同版原生复验报告通过，飞线另查', 'failed': '同版原生复验报告有未通过项',
                      'stale': '原生复验报告已过期', 'unavailable': '缺少可用的同版原生复验报告',
                      'unverified': '原生复验证据不完整'}[state])
        cam = report.get('manufacturingEvidence', {})
        _cam_feedback(cam, record, facts)
        knowledge = report.get('knowledge', {})
        parameter_conflict = report.get('parameterEvidence', {}).get('status') == 'conflict'
        if parameter_conflict:
            record('mustFix', source='parameterEvidence', target='资料与保存值冲突',
                   recheck='核对指定原文与保存值，解决冲突后按同一资料重查。')
        for row in knowledge.get('checks', []):
            check(row, 'knowledge.checks')
        if len(knowledge.get('conflicts', [])) > int(parameter_conflict):
            record('needsReview', source='knowledge.conflicts', target='资料或交付依据',
                   recheck='逐项核对冲突来源，再按同一工况与版本复查。')
        if 'sheetReview' in report:
            check(report['sheetReview']['drawing'], 'sheetReview.drawing')
        for row in report.get('sheetReviews', []):
            check(dict(row, target=row['sheet'], rule='07', impact='图面可读性',
                       recheck='单传 sheet 查看该页明细，核对同版整页和局部图。'), 'sheetReviews')
        for row in report.get('uncheckedRequests', []):
            record('needsReview', source='uncheckedRequests', target=row['input'], recheck=row['reason']+'，另行取证。')
        for field in ('manufacturingEvidence', 'thermalScenario', 'parameterEvidence'):
            item = report.get(field)
            if item and item['status'] not in ('not_provided', 'compared', 'conflict'):
                record('needsReview', source=field, target=field, status=item['status'],
                       recheck='核对专项适用条件及缺失证据，不能据此放行。')
        confirmed = _arc_evidence(findings, cam)
        pending = findings.pending.copy()
        samples = findings.examples.copy()
        for layer, sample in findings.arc_examples.items():
            if layer not in confirmed:
                samples.setdefault('unknown', sample)
        examples = [_geometry_item(report, sample) for sample in samples.values()]
        progress['geometry'] = dict(total=report['total'], byLevel=dict(findings.levels), examples=examples)
        if confirmed:
            count = sum(confirmed.values())
            pending['丝印'] -= count
            progress['geometry']['arcCandidatesClearOfWindows'] = count
            facts.append(f'保存几何的 {count} 处圆弧候选，同版 Gerber 对应面均未压窗或相切，不重复返修')
        for item in examples:
            level = item['level']
            amount = findings.levels[level] - (sum(confirmed.values()) if level == 'unknown' else 0)
            record('suggestions' if level == 'style' else 'needsReview', amount, **item)
        if pending.total():
            facts.append('、'.join(f'{count} 处{kind}候选' for kind, count in pending.items() if count) + '待核实')
        if delta.get('changeStrategy'):
            facts.append(delta['suggestion'].rstrip('。'))
    if groups['mustFix']['count']:
        first = groups['mustFix']['examples'][0]
        detail = '、'.join(first.get('issues', [])) or first['target']
        facts.append(f"必须修复 {groups['mustFix']['count']} 项，优先处理：{detail}")
    if pending_pages:
        facts.append(f'{len(pending_pages)} 页图面待核实')
    other = groups['needsReview']['count'] - len(pending_pages)
    if bound is not None:
        other -= pending.total() + int(native_group == 'needsReview')
    if other:
        facts.append(f'另有 {other} 项依据或专项待核实')
    if groups['suggestions']['count']:
        facts.append(f"建议优化 {groups['suggestions']['count']} 处转角，不作电气判错")
    passed_checks = groups['passed']['count'] - int(bound is not None and native_group == 'passed')
    if passed_checks:
        facts.append(f'已通过 {passed_checks} 项分项检查')
    progress['summary'] = '。'.join(facts or ['本次无适用结论']) + '。'
    priority = next((v['examples'][0] for k, v in groups.items() if k != 'passed' and v['count']), None)
    progress['nextAction'] = (priority['target'] + '：' + priority['recheck'] if priority else
                              '仅列明项目有结论，继续核对未覆盖项。')
    return progress
