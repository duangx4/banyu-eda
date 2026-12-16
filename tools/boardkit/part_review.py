"""核对本机规格书，按需读取嘉立创系统库符号和焊盘。不会修改已有工程或个人库。"""
import argparse
import json
from pathlib import Path
import re
import subprocess
from tempfile import mkdtemp

from .datasheet import extract, single
from .design import require
from .land_pattern import compare_pads
from .native import ROOT, RUNS, ScratchProject, load, save


TOPICS = {'feedback':('Programming the Output Voltage',),
          'passives':('External Component Selection','Capacitor Selection'),
          'layout':('Layout Guidelines',), 'thermal':('Thermal Considerations','Layout Guidelines')}


def citations(notes, selection):
    require(selection.keys()==TOPICS.keys(),'缺少规格书证据类别')
    result = {}
    for category, raw in selection.items():
        require(re.fullmatch(r'(?:\d{1,3}(?:,\s*\d{1,3}){0,3})?',raw),'证据编号格式不符')
        ids = [int(n) for n in raw.split(',')] if raw else []
        require(len(set(ids))==len(ids) and all(1<=n<=len(notes) for n in ids),'无效或重复的证据编号')
        for n in ids:
            row = notes[n-1]
            require(row['topic'] in TOPICS[category], '摘录与证据分类不符 '+category)
        result[category] = ids
    require(any(result.values()),'未选出可复核的证据')
    return result


def interpret(report,bun):
    notes = report['application']['notes']
    lines = []
    for n,row in enumerate(notes,1):
        choices = [k for k,v in TOPICS.items() if row['topic'] in v]
        if choices:
            lines.append([n,choices,row['text']])
    require(lines and len(notes)<=999, '没有适合模型筛选的章节或摘录过多')
    request = '数组每行依次是编号、可用类别、公开手册摘录。'+json.dumps(
        dict(mpn=report['mpn'],exposed=bool(report['thermalPad']),notes=lines),ensure_ascii=False)
    require(len(request)<=18000 and 'lcsc_' not in request.lower(), '公开摘录超出限制')
    command = [bun,'--no-env-file','--no-install',str(ROOT/'experiments/omp-base/wish.mjs'),'--datasheet']
    proc = subprocess.run(command,cwd=ROOT,input=json.dumps(dict(request=request))+'\n',
                          encoding='utf8',capture_output=True,timeout=205)
    reply = json.loads(proc.stdout)
    require(proc.returncode==0 and 'done' in reply,reply.get('failure','规格书模型调用未完成'))
    trace = reply['done']
    require(trace['model']=='deepseek-v4.1-flash' and trace['omp']=='19.6.0' and trace['tools']==['cite_rules'],
            '模型身份或工具记录不匹配')
    trace['citations'] = citations(notes,trace['citations'])
    return trace


def exact(hits, mpn, code):
    matches = [row for row in hits if row[1]==mpn]
    if code:
        matches = [row for row in matches if row[0]==code]
        require(matches, '指定 C 编号与订购型号未同时命中')
    if not matches:
        require(len(hits)<30, '查询结果已截断，需指定 C 编号')
        return None
    return single(matches, '同型号有多条结果，请指定 C 编号')


def probe(mpn, code):
    project = ScratchProject('BanyuPartReview')
    project.new()
    query = code or mpn
    hits = project.stage('search',queries=[query])[query]
    row = exact(hits,mpn,code)
    if row:
        project.stage('devices',catalog={'U1':dict(query=query,code=row[0],mpn=mpn,
                                                   footprint=row[2],maker=row[4],x=250,y=250)},
                      inspectLibraryOnly=True)
        project.stage('sync')
    return project.folder


def compare_library(report, folder, code):
    mpn = report['mpn']
    hits = load(folder/'search.json')
    query = code or mpn
    require(query in hits and isinstance(hits[query],list),'缺少相同检索词的原生记录')
    hit = exact(hits[query],mpn,code)
    if not hit:
        return None
    devices, board = load(folder/'devices.json'),load(folder/'sync.json')
    ref = single([k for k,v in devices['picks'].items() if v[:3]==hit[:3]],'库检索与符号记录不一致')
    symbol, pcb = devices['parts'][ref], board[ref]
    require(symbol['mpn']==mpn and pcb['code']==hit[0] and pcb['footprint']==hit[2], '同步后料号或封装改变')
    pins = {str(n):name for n,name,*_ in symbol['pins']}
    require(len(pins)==len(symbol['pins']), '原生符号包含重复编号')
    expected = report['table']['pins']
    for n,label in expected.items():
        require(pins.get(n)==label, f'符号 {n} 脚与手册不符，预期 {label}，实际 {pins.get(n)}')
    ep = report['thermalPad']
    require(len(pins)==len(expected)+bool(ep), '符号附加焊盘数量不符')
    link = None
    if ep:
        pad = ep['number']
        require(pins.get(pad) in ('PAD','EP','EPAD','Exposed Pad','Thermal Pad'), '符号未标识散热焊盘')
        target = single([n for n,label in expected.items() if label==ep['connectTo']], '散热焊盘目标脚不唯一')
        nets = {str(n):net for n,net,*_ in pcb['pads']}
        if any(nets.values()):
            require(nets.get(target) and nets.get(pad)==nets[target], '散热焊盘与指定引脚不同网')
        link = dict(pins=[pad,target],verified=bool(nets.get(pad)))
    geometry = compare_pads(report['land'],pcb['pads'])
    if not hit[3]:
        report['review'].append('没有 3D 模型，需另外复核装配干涉')
    # Local review thresholds, not factory tolerances or an equivalence guarantee.
    if geometry['maxOffsetMm']>0.03 or geometry['maxSizeDeltaMm']>0.03:
        report['review'].append('库焊盘与原厂示例相差超过 0.03 mm，请复核焊盘尺寸和焊接工艺')
    if not hit[2].startswith(report['part']['package']+'-'):
        report['review'].append('库封装名称与原厂名称不同，请对照图纸')
    return dict(code=hit[0],mpn=mpn,maker=hit[4],footprint=hit[2],pins=pins,
                geometry=geometry,requiredSameNet=link)


def review(report, *, code=None, folder=None, live=False, draft=False, output=None):
    if report['issues']:
        return 'blocked'
    if live:
        folder = probe(report['mpn'],code)
    if folder is not None:
        report['lookup'] = dict(run=folder.name,source='live' if live else 'snapshot')
        report['library'] = compare_library(report,folder,code)
        if report['library']:
            return 'review' if report['review'] else 'compared'
        report['review'].append('本次未检出完全相同的型号')
        if draft:
            from .part_draft import write_draft
            report['draft'] = write_draft(report,output)
            if live:
                from .part_native import build_native
                report['draft']['native'] = build_native(report)
            return 'draft'
        return 'review'
    return 'review' if report['review'] else 'extracted'


def main(argv,bun):
    parser = argparse.ArgumentParser(prog='banyu datasheet',description=__doc__)
    parser.add_argument('mpn',help='完整订购型号')
    parser.add_argument('--pdf',type=Path,required=True,help='本机原厂 PDF')
    parser.add_argument('--ocr-page',type=int,help='本机 OCR 辅助核对指定页，保留原图，不参与自动判定')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--eda',action='store_true',help='在新建临时工程中查库、放置并同步器件')
    source.add_argument('--snapshot',type=Path,help='使用指定的本机查库记录复核')
    parser.add_argument('--code',help='精确匹配商城 C 编号及型号')
    parser.add_argument('--model',choices=['deepseek'],help='允许 OMP 向 DeepSeek 发送型号和公开手册摘录筛选设计依据，可能计费')
    parser.add_argument('--draft-if-missing',action='store_true',help='缺库时生成 KiCad 草稿，--eda 模式还生成独立嘉立创工程并重开核对')
    args = parser.parse_args(argv)
    if args.code and not re.fullmatch(r'C[0-9]+',args.code):
        parser.error('C 编号格式不正确')
    if args.code and args.draft_if_missing:
        parser.error('缺库判定请仅按完整型号查询，C 编号不符会中止核对')
    if (args.code or args.draft_if_missing) and not (args.eda or args.snapshot):
        parser.error('指定 C 编号或缺库草稿需要 --eda 或 --snapshot')
    RUNS.mkdir(exist_ok=True)
    out = Path(mkdtemp(dir=RUNS,prefix='datasheet-'))
    report = dict(issues=[],review=[],approved=False)
    try:
        report = extract(args.pdf,args.mpn,ocr_page=args.ocr_page,output=out)
        if args.model and not report['issues']:
            report['selection'] = interpret(report,bun)
        report['status'] = review(report,code=args.code,folder=args.snapshot,live=args.eda,
                                  draft=args.draft_if_missing,output=out)
    except ImportError as e:
        report['issues'].append('缺少依赖，请安装 tools/boardkit/requirements.txt '+str(e.name))
    except (OSError,KeyError,IndexError,TypeError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        report['issues'].append(str(e)[:280])
    if report['issues']:
        report['status'] = 'blocked'
    save(out/'report.json',report)
    from .part_report import render
    render(report,out,args.pdf)
    print('核对报告',out/'index.html')
    print('结果',report['status'])
    for item in report['issues']+report['review']:
        print(item)
    return int(report['status'] in ('blocked','review','draft'))
