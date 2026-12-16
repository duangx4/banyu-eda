'''在嘉立创 EDA 中串行复跑三项参赛案例，保留原件与每次运行的独立证据。'''
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.boardkit.command import build_box
from tools.boardkit.delivery import bill, copper
from tools.boardkit.design import read_design, require, revise
from tools.boardkit.native import CLI, RUNS, load, save
from tools.boardkit.operations import Toolbox, local_plan
from tools.boardkit.report import render_report
from tools.boardkit.rule_advice import advise


def run_script(script,*args,expected=0):
    proc = subprocess.run([sys.executable,'-B','-X','utf8',script,*args],cwd=ROOT,
                          capture_output=bool(expected),encoding='utf8')
    require(proc.returncode==expected,f'{script} 退出码 {proc.returncode}，预期 {expected}')


def timing(folder):
    tool = 'practice/555-breathing/tools/revise_timing.py'
    run_script(tool,'cases/555-r4/missing-period.json',folder/'missing',expected=1)
    missing = load(folder/'missing/result.json')
    require(not missing['passed'] and missing['stage']=='validate_request' and not missing['sessions']
            and 'targetPeriodSeconds' in missing['error'],'缺参工况未在编辑前停止')
    print('通过 R4 缺参拦截，未打开编辑器会话',flush=True)
    run_script(tool,'cases/555-r4/request.json',folder/'r4')
    result = load(folder/'r4/result.json')
    plan = load(folder/'r4/plan.json')
    verification = load(folder/'r4/verification.json')
    require(result['passed'] and result['baselineUnchanged'] and verification['passed']
            and set(verification['bomChanges'])=={'R4'} and abs(plan['predictedPeriodSeconds']-4)<=.4,
            'R4 计算或原生复验未通过')
    return dict(missingSessions=0,periodSeconds=plan['predictedPeriodSeconds'],ohms=plan['selectedResistanceOhms'],
                pins=verification['versions']['v2']['pcbPins']['checked'],evidence='r4/verification.json')


def connector(folder):
    run_script('cases/j2-connector/revise_connector.py',folder/'j2','--preview')
    run_script('cases/j2-connector/verify_fixture.py',folder/'j2',folder/'fit')
    result = load(folder/'j2/result.json')
    fixture = load(folder/'fit/result.json')
    require(result['passed'] and result['baselineUnchanged'] and fixture['passed'] and
            all(s['closed'] for s in result['sessions']+fixture['sessions']),'J2 原件或装配工况复核失败')
    return dict(part=result['bomJ2']['mpn'],gapMm=fixture['positive']['clearance']['signedGapMm'],
                wrongPins=len(fixture['reversed-polarity']['polarityMismatches']),
                intrusionMm=fixture['enclosure-interference']['clearance']['intrusionMm'],evidence='fit/result.json')


def frozen_copper(board,width):
    lines,vias = copper(board)
    require(sorted(row[6] for row in lines if row[0]=='AUX')==[width]*4,'AUX 实际线宽或段数不符')
    return sorted(row for row in lines if row[0]!='AUX'),sorted(vias)


def indicator(folder):
    source = ROOT/'cases/boardkit'
    data = read_design(source/'indicator.toml')
    with (source/'widen.toml').open('rb') as f:
        changes = tomllib.load(f)['changes']
    updated = revise(data,changes)
    profile = (source/'indicator-rules.toml').read_bytes()
    original,_ = build_box(Toolbox(data),None)
    before = Toolbox(data,original)
    first = advise(before,profile,before.read('rules'))
    save(folder/'aux-before-rules.json',first)
    issues = [row for row in first['project']['checks'] if row['status']!='met']
    require(len(issues)==1 and issues[0]['scope']=='AUX' and issues[0].get('below')==4
            and first['project']['suggestedChanges']==changes,'AUX 原板线宽建议与指定变更不一致')
    change = Toolbox(updated,original,base=data,nets=['AUX'])
    try:
        local_plan(change.previous,updated,['LOGIC'])
    except ValueError as error:
        require('重布网络与线宽变更范围不符' in str(error),'非预期的错网拒绝原因')
    else:
        raise ValueError('错选 LOGIC 未拦截')
    modified,_ = build_box(change,['AUX'])
    after = Toolbox(updated,modified)
    second = advise(after,profile,after.read('rules'))
    save(folder/'aux-after-rules.json',second)
    require(second['project']['status']=='met' and not second['project']['suggestedChanges'],'AUX 改版未满足项目规则')
    lines,vias = frozen_copper(before.board,.30)
    require((lines,vias)==frozen_copper(after.board,.45) and (len(lines),len(vias))==(10,4),'原生非目标走线或过孔改变')
    require(bill(original/'BOM.csv')==bill(modified/'BOM.csv') and before.report['files'].keys()==after.report['files'].keys(),
            '物料或原生文件集合改变')
    return dict(original=original.name,modified=modified.name,otherLines=len(lines),vias=len(vias),wrongNetRejected=True,
                ruleReports=['aux-before-rules.json','aux-after-rules.json'],archiveSha256=after.report['archiveSha256'],
                review=render_report(modified).relative_to(RUNS).as_posix())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',action='store_true',required=True,help='新建测试副本并调用本机嘉立创 EDA')
    parser.parse_args()
    RUNS.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix='cases-',dir=RUNS))
    path = folder/'index.json'
    print('复跑索引',path,flush=True)
    report = dict(passed=False,cases={})
    try:
        doctor = CLI['cli']('doctor')
        require(doctor['connected'] and doctor['versionMatch'],'嘉立创 EDA 未连接或版本不符')
        report['editor'] = doctor['bridgeVersion']
        for name,run in [('R4',timing),('J2',connector),('AUX',indicator)]:
            print('开始',name,flush=True)
            report['current'] = name
            save(path,report)
            start = monotonic()
            result = run(folder)
            report['cases'][name] = dict(result,elapsedSec=round(monotonic()-start,2))
            print('通过',name,report['cases'][name],flush=True)
        report.update(passed=True,current='complete')
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        save(path,report)


if __name__=='__main__':
    main()
