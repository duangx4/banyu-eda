"""Read frozen X1 archives and produce a local PCB review without a model or editor."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / 'native-replay'
CHECKER = ROOT / 'practice/B05/critical_paths.py'
ARCHIVES = {
    'B': ('X1-B', '947b86f51df4a023d7b0358151d58dc00c18d36cf7f5d14dec6c9902dfdf66c7'),
    'C.2': ('X1-C-2-power-20261213-095239-924276', '196a106aa7d9c6884dd7e7f3f83d67f0209ffb76a7fa79ad644f8ea092f1e74b'),
}
EXPORTS = ('verification.json', 'electrical.json', 'final.json', 'BOM.csv', 'pcb.json', 'sch.json', 'Gerber.zip')


def snapshot(folder, expected, exports=EXPORTS):
    def digest(path):
        return sha256(path.read_bytes()).hexdigest()

    fingerprints = {name: digest(folder / name) for name in exports}
    if sha256(''.join(fingerprints.values()).encode('ascii')).hexdigest() != expected:
        raise ValueError('归档导出与冻结记录不符')
    files = json.loads((folder / 'verification.json').read_bytes())['files']
    project = folder / ('BanyuX1-' + folder.name.split('-')[1])
    for name, file_hash in files.items():
        matches = list(project.rglob(name))
        if len(matches) != 1 or digest(matches[0]) != file_hash:
            raise ValueError('原生工程文件缺失、重复或摘要变化')
    return files['PCB1.epcb2'], fingerprints['Gerber.zip']


def measure(revision):
    # x1.py binds its paths at import time. Isolate each revision in a fresh process.
    run, expected = ARCHIVES[revision]
    folder = RUNS / run
    before = snapshot(folder, expected)
    env = dict(os.environ, BANYU_X1_REV=revision[0], BANYU_X1_RUN=run)
    proc = subprocess.run([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(CHECKER)],
                          env=env, cwd=ROOT, timeout=20, capture_output=True, check=True)
    report = json.loads(proc.stdout)
    if (report['run'] != run or report['pins'] != 356 or before != snapshot(folder, expected)
            or before != (report['pcb'], report['gerber'])):
        raise ValueError('工程版本、针脚或检查前后摘要不一致')
    return report


def findings(report):
    paths, timing = report['main_paths'], report['sdio']
    data = [paths[f'SD_D{i} U1.{u}-J3.{j}'] for i, (u, j) in enumerate([(39, 7), (40, 8), (51, 1), (52, 2)])]
    flags = timing['at_least_10mm']
    window = timing['clock_only_open_interval_mm']
    actions = []
    if 'data_range' in flags:
        actions.append('先缩小数据组内长度差，单改时钟无法解决组内偏差。')
    if window and timing['fixed_vias_min_mm'] >= window[1]:
        actions.append('原换层点限制时钟缩短，先调整时钟换层点，再评估源端串阻位置。')
    if not timing['equal_data_vias']:
        actions.append('重排 D0 扇出，让数据主线过孔数一致，复查换层回流。保留必要的地孔和供电孔。')
    if any('loop' in d for d in data):
        actions.append('检查数据线上拉支路与主线重复接入形成的小环。')
    if paths['HSE_OUT Y1.3-C15.1']['mm'] > paths['HSE_IN Y1.1-C14.1']['mm']:
        actions.append('主晶振输出侧负载电容走线较长，优先靠近晶振，核对寄生和起振裕量。')
    outliers = [i for i in range(4) if f'd{i}_ck' in flags]
    return {
        'dataSpreadOverLimit': 'data_range' in flags,
        'clockOutliers': [f'D{i}' for i in outliers] + (['CMD'] if 'cmd_ck' in flags else []),
        'shorterThanClock': [f'D{i}' for i in outliers if data[i]['mm'] < timing['clock_mm']],
        'equalDataVias': timing['equal_data_vias'],
        'dataVias': [p['vias'] for p in data],
        'dataReturnGaps': [f'D{i}' for i, d in enumerate(data) if d['outer_gap_mm'] > 0],
        'dataLoops': [f'D{i}' for i, d in enumerate(data) if 'loop' in d],
        'canMainVias': any(paths[key]['vias'] for key in ('CAN_H U9.7-J5.1', 'CAN_L U9.6-J5.2')),
        'canTerminationVias': bool(paths['TERM R29.2-SW3.1']['vias'] or paths['CAN_L U9.6-J5.2']['off_path_vias']),
        'hseOutGap': paths['HSE_OUT U1.6-Y1.3']['outer_gap_mm'] > 0,
        'actions': actions,
    }


def describe(summary, local):
    rows = []
    diff = summary.get('comparison')
    if diff:
        b, c = local['B'], local['C.2']
        spread = '缩小到' if diff['dataSpreadReduced'] else '变为'
        clock = '有变化' if diff['clockLengthChanged'] else '未变'
        rows.append(f"X1-B 到 C.2 的 SDIO 数据组内长度差从 {b['sdio']['delta_mm']['data_range']:.3f} mm "
                    f"{spread} {c['sdio']['delta_mm']['data_range']:.3f} mm。"
                    f"CK 长度{clock}，全板过孔由 {b['vias']} 个变为 {c['vias']} 个。")
    for rev, report in local.items():
        board = summary['boards'][rev]
        timing = report['sdio']
        delta = timing['delta_mm']
        gaps = '、'.join(board['dataReturnGaps'])
        skew = '、'.join(f"{name} {'短' if name in board['shorterThanClock'] else '长'} "
                        f"{delta[name.lower() + '_ck']:.3f} mm" for name in board['clockOutliers'])
        limit = '未通过' if board['dataSpreadOverLimit'] else '通过'
        via_counts = '、'.join(map(str, board['dataVias']))
        rows.append(f"X1-{rev} 的 CK 为 {timing['clock_mm']:.3f} mm，{skew}。"
                    f"数据组内差 {delta['data_range']:.3f} mm，{limit}组内差筛查（要求小于 10 mm）。"
                    f"D0 至 D3 主线过孔数依次为 {via_counts}。")
        if gaps:
            rows.append(f'{gaps} 外层走线下方存在参考铜缺口，需复查回流连续性。')
        if board['dataLoops']:
            rows.append('、'.join(board['dataLoops']) + ' 上拉支路再次接入主线，形成小环。')
        rows.append(f"{rev} 主晶振输出主线的外层参考铜额外缺口为 "
                    f"{report['main_paths']['HSE_OUT U1.6-Y1.3']['outer_gap_mm']:.3f} mm。")
    base = 'C.2' if diff else summary['revision']
    board = summary['boards'][base]
    if not board['canMainVias'] and board['canTerminationVias']:
        rows.append(f'{base} 的 CAN_H 和 CAN_L 主线均无过孔，终端支路仍有换层。')
    rows.append(f'以 {base} 为基础，建议按以下顺序改版。')
    ordered = board['actions'] + summary['followUp']
    rows.extend(f'{i}. {action}' for i, action in enumerate(ordered, 1))
    rows.append(summary['scope'] + '。未修改工程。')
    return '\n'.join(rows)


def review(revision):
    if revision not in (*ARCHIVES, 'compare'):
        raise ValueError('仅支持 B、C.2 或 compare')
    selected = list(ARCHIVES) if revision == 'compare' else [revision]
    local = {rev: measure(rev) for rev in selected}
    summary = {
        'status': 'reviewed', 'revision': revision, 'scope': '只读归档几何复核，阻抗待核，未做实板验证',
        'boards': {rev: findings(report) for rev, report in local.items()},
        'followUp': ['CAN 总线同层成对走线，缩短可切换终端支路。',
                     '核算稳压输入主干铜宽，评估加宽或铺铜。同步降压由低侧开关续流，缩小电容与功率地回路，控制开关节点铜面积。'],
    }
    if revision == 'compare':
        b, c = local['B'], local['C.2']
        summary['comparison'] = {
            'dataSpreadReduced': c['sdio']['delta_mm']['data_range'] < b['sdio']['delta_mm']['data_range'],
            'clockLengthChanged': c['sdio']['clock_mm'] != b['sdio']['clock_mm'],
            'fewerViasOverall': c['vias'] < b['vias'],
        }
    return {'summary': summary, 'local': local, 'answer': describe(summary, local)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('revision', choices=[*ARCHIVES, 'compare'])
    parser.add_argument('--text', action='store_true', help='只打印本机中文报告')
    args = parser.parse_args()
    try:
        result = review(args.revision)
        print(result['answer'] if args.text else json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f'无法复核 X1，检查本机归档与 Python 依赖 ({type(error).__name__})\n')
