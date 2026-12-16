'''板语通用工具。默认只读，--build 在本机新建工程，--run 读取已验收结果。'''
import argparse
import json
from pathlib import Path
import re
from tempfile import mkdtemp
import tomllib
from zipfile import BadZipFile

from .design import read_design, require, revise, validate
from .native import Job, RUNS, load, save
from .operations import GROUPS, CATALOG, Toolbox, local_plan

MATCH = {
    'project':'工程|概况','diff':'对比|差异|变化','search':'搜索|查料','datasheet':'手册|数据表|规格书',
    'pinout':'引脚|脚位|针脚|排针','parts':'器件|元件','connect':'连接|网表','sheet':'原理图|排版',
    'power':'电源|电流|供电|功耗','calculate':'限流|参数|LED','compatibility':'兼容|电压|电平',
    'outline':'板框|禁布','layout':'布局|焊盘','optimize':'缩短|靠近','route':'走线|布线','reroute':'重布',
    'copper':'铜|过孔','rules':'ERC|DRC|规则','integrity':'完整性|夹角|直角|线长|线宽|锐角',
    'dfm':'制造|DFM|阻焊|钢网|丝印','bom':'BOM|物料','gerber':'GERBER|生产文件','recheck':'复验|验收',
    'spacing':'装配|干涉|贴得?太近|间距|净距',
}


def choose(box, request, use=None, select=None):
    results = {}
    audit = ['rules','integrity','dfm','spacing'] if not use and re.search('审板|全面检查',request) else []
    def call(name):
        require(name in box.options and name not in results,'未知、不可用或重复工具 '+str(name))
        value = box.read(name)
        results[name] = value
        if name=='datasheet' and 'issues' in value and box.mpn:
            return dict(pins=len(value.get('table',{}).get('pins',{})),issues=len(value['issues']),review=len(value['review']))
        if name == 'integrity':
            return dict(nets=len(value['nets']),right=len(value['right']),acute=len(value['acute']))
        if name == 'rules':
            return value
        if name == 'spacing':
            return dict(checked=value['checked'],pairs=value['pairs'],missing=len(value['missing']))
        if name == 'optimize':
            return dict(candidates=int(value['candidate'] is not None))
        return dict(items=len(value) if isinstance(value,(dict,list)) else int(value))
    trace = None
    if select:
        catalog = {key:v for key,v in CATALOG.items() if key in box.options}
        trace = select(dict(scope='kit',catalog=catalog),call)
        required = audit or (['spacing'] if re.search(MATCH['spacing'],request) else [])
        require(set(required)<=results.keys(),'只读工具未完成所需检查：'+', '.join(sorted(set(required)-results.keys())))
    else:
        names = use or audit or [key for key,pattern in MATCH.items() if re.search(pattern,request,re.I)]
        for name in names:
            call(name)
    require(results,'未选择检查，请明确需要检查的内容')
    return dict(steps=list(results),results=results,selection=trace)


def build_box(box,nets):
    from .delivery import build
    previous = local_plan(box.previous,box.data,nets) if nets else None
    folder, result = build(box.data,previous,nets)
    if previous:
        from .operations import checked_run
        def kept(route):
            return {key:sorted(row for row in route[key] if row[0] not in nets) for key in ('lines','vias')}
        frozen = kept(previous)
        try:
            require(kept(load(folder/'routing.json')) == frozen and kept(checked_run(box.folder)[2]) == frozen,
                    '局部改线影响了其他网络')
            result['retained'] = dict(rerouted=nets,lines=len(frozen['lines']),vias=len(frozen['vias']))
        except Exception as error:
            result.update(passed=False,current='compare',error=str(error))
            raise
        finally:
            save(folder/'run.json',result)
    return folder,result


def main(argv, select_omp):
    parser = argparse.ArgumentParser(prog='banyu.py kit',description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--design',type=Path,help='TOML 设计输入')
    source.add_argument('--run',type=Path,help='已验收的 boardkit 运行目录')
    parser.add_argument('--changes',type=Path,help='TOML 批量变更')
    parser.add_argument('--nets',nargs='+',help='在已验收的工程上限定重布网络')
    parser.add_argument('--keyword',default='',help='检索词')
    parser.add_argument('--pdf',type=Path,help='检索本机可提取文本的手册')
    parser.add_argument('--mpn',help='按完整订购型号解析 --pdf，与 --keyword 分开使用')
    parser.add_argument('--pair',nargs=2,help='优化候选引脚对，如 R11.2 LED1.1')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--list',action='store_true',help='按类别列出工具')
    action.add_argument('--build',action='store_true',help='授权新建独立工程、自动布线、打包并重开复验')
    action.add_argument('--report',action='store_true',help='为已验收的 --run 导出独立的本地评审页和工程副本')
    action.add_argument('--rule-profile',type=Path,help='在已验收的 --run 上只读核对 TOML 中的项目与制造要求')
    action.add_argument('--library',nargs='+',help='在空工程实时查询嘉立创器件库')
    action.add_argument('--use',nargs='+',choices=list(MATCH),help='依次执行本机只读工具')
    action.add_argument('--model',choices=['deepseek','astra','sol'],help='仅发送题面与计数，让模型选择只读工具')
    parser.add_argument('request',nargs='?',help='只读检查题面')
    args = parser.parse_args(argv)
    try:
        if args.list or not argv:
            for group, tools in GROUPS.items():
                print(group,'  '.join(f'{name} {label}' for name,label in tools.items()))
            return 0
        require(args.design or args.run,'请选择 --design 或 --run')
        if args.rule_profile:
            require(args.run and not (args.changes or args.nets or args.request or args.pdf or args.mpn or args.pair or args.keyword),
                    '规则建议只接受 --run 和 --rule-profile')
        if args.mpn:
            require(args.pdf and not (args.keyword or args.build or args.report or args.library),
                    '指定 --mpn 需要 --pdf 且仅用于本机读取')
        if args.report:
            require(args.run and not (args.request or args.changes or args.nets),'评审页需要一个未修改的已验收 --run')
            from .report import render_report
            print('本地评审',render_report(args.run))
            return 0
        base = read_design(args.design) if args.design else load(args.run/'design.json')
        validate(base)
        data = base
        if args.changes:
            with args.changes.open('rb') as f:
                data = revise(base,tomllib.load(f)['changes'])
        require(not args.nets or args.run,'重布网络需要 --run')
        box = Toolbox(data,args.run,base=base if args.changes else None,keyword=args.keyword,
                      pdf=args.pdf,pair=args.pair,nets=args.nets,mpn=args.mpn)
        if args.build:
            require(not args.request,'建板请仅指定结构化输入，题面仅用于只读检查')
            folder,report = build_box(box,args.nets)
            print('工程',folder/data['name']/(data['name']+'.eprj3'))
            print('评审包',folder/report['archive'])
            print('验收记录',folder/'run.json')
            from .report import render_report
            print('本地评审',render_report(folder))
            print(json.dumps({k:v for k,v in report['checks'].items() if k!='physical'},ensure_ascii=False))
            return 0
        if args.library:
            require(not args.request and 1 <= len(args.library) <= 30,'请给出 1 至 30 个器件库检索词')
            job = Job(data)
            job.new()
            result = job.stage('search',queries=args.library)
            print('检索报告',job.folder/'search.json')
            print(json.dumps(result,ensure_ascii=False))
            return 0
        require(not args.model or args.request, '模型模式需要只读题面')
        select = None
        if args.model:
            def select(plan,call):
                return select_omp(args.model,args.request,plan,call)
        default = ['rules'] if args.rule_profile else ['datasheet'] if args.mpn else ['project']
        result = choose(box,args.request or '',args.use or (default if not args.request else None),select)
        if args.rule_profile:
            from .rule_advice import advise, describe as describe_advice
            result['ruleAdvice'] = advise(box,args.rule_profile.read_bytes(),result['results']['rules'])
        require(not args.mpn or 'datasheet' in result['results'],'指定型号但未执行规格书解析')
        RUNS.mkdir(exist_ok=True)
        path = Path(mkdtemp(dir=RUNS,prefix='kit-report-'))/'report.json'
        save(path,result)
        for name,value in result['results'].items():
            if name=='spacing':
                from pcb_spacing import describe
                print(describe(value))
                continue
            text = json.dumps(value,ensure_ascii=False)
            print(name,text if len(text) <= 500 else f'{len(value)} 项，详见报告')
        if args.rule_profile:
            print(describe_advice(result['ruleAdvice']))
        print('报告',path)
        if args.rule_profile:
            return int(result['ruleAdvice']['project']['status']!='met')
        info = result['results'].get('datasheet',{}) if args.mpn else {}
        return int(bool(info.get('issues') or info.get('review')) or result['results'].get('spacing',{}).get('status','clear')!='clear')
    except (ImportError,OSError,KeyError,IndexError,TypeError,ValueError,RuntimeError,BadZipFile) as error:
        parser.exit(1,str(error)+'\n')
