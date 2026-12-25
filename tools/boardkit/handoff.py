'''Protect routed edits across a verified BoardKit inlet revision. No model or network required.'''
import argparse
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import json
import re
import sys
from zipfile import BadZipFile

from . import inlet
from .delivery import Layout, MIL, bill, copper, group_lines
from .design import require
from .native import RUNS, load
from .operations import checked_run
from .wish import digest, implementation


@dataclass
class Revision:
    folder: Path
    design: dict
    board: Layout
    report: dict

    @property
    def sha(self):
        return self.report['archiveSha256']

    @classmethod
    def read(cls, name):
        require(re.fullmatch(r'boardkit-[a-z0-9_-]{1,64}',name), '请选择本地 BoardKit 归档编号')
        folder = RUNS/name
        require(folder.resolve()==folder and folder.is_dir(), '归档不存在或路径不符')
        design,board,_,report = checked_run(folder)
        require(design.get('breakouts') and 'J1' in design['parts'], '需要全引出双层板')
        validate_layers(board)
        return cls(folder,design,board,report)


def validate_layers(board):
    _validate_layers(board, observation=False)


def validate_observation(board):
    """Only for saved PCB queries. Checkout and repair always use validate_layers."""
    _validate_layers(board, observation=True)


def _validate_layers(board, *, observation):
    signal_layers = {1, 2}
    if observation:
        signal_layers.update(json.loads(ident)[1] for (kind, ident), row in board.pcb.items()
                             if kind == 'LAYER' and row['layerType'] == 'SIGNAL' and row['use'])
    for (kind,_),row in board.pcb.items():
        if kind=='LAYER' and row['layerType'] in ('SIGNAL','PLANE','INTERNAL'):
            require(not row['use'] or (observation and row['layerType']=='SIGNAL'), '不支持启用内层的 PCB')
        if kind in ('LINE','VIA'):
            require(isinstance(row['netName'],str) and row['netName'].strip(), '需要带网络的线孔')
            fields = ('startX','startY','endX','endY','width') if kind=='LINE' else ('centerX','centerY','holeDiameter','viaDiameter')
            require(all(type(row[k]) in (float,int) and isfinite(row[k]) and abs(row[k])<1e8 for k in fields), '线孔数据无效')
        if kind=='LINE':
            require(row['layerId'] in signal_layers and round(row['width']*MIL,4)>0, '仅支持双层带网络的直线')
            require(any(round(row['start'+k]*MIL,4)!=round(row['end'+k]*MIL,4) for k in 'XY'),'走线长度不足')
        if kind=='VIA':
            require(row['viaType']=='NORMAL' and 0<row['holeDiameter']<row['viaDiameter'], '仅支持普通带网络过孔')
        if kind=='POLY':
            require(row['layerId'] not in signal_layers,'不支持铜层折线')
        if observation and kind == 'REGION' and row.get('regionType') == 'CONSTRAINT':
            require(row.get('layerId') in signal_layers and row.get('path'), '约束区域缺少层或路径')
            continue
        if observation and kind == 'PAD':
            pad, hole = row.get('defaultPad') or {}, row.get('hole') or {}
            values = [row.get('centerX'), row.get('centerY'), hole.get('width')]
            require(all(type(v) in (int,float) and isfinite(v) and abs(v)<1e8 for v in values)
                    and row.get('layerId') == 12 and row.get('plated') is False and not row.get('netName')
                    and not row.get('specialPad') and not row.get('padOffsetX') and not row.get('padOffsetY')
                    and pad.get('padType') == 'ELLIPSE' and hole.get('holeType') == 'ROUND'
                    and 0 < hole['width'] == hole.get('height') == pad.get('width') == pad.get('height'),
                    '只读独立 PAD 仅支持无网络的同心圆形非金属化孔')
            continue
        require(kind not in ('ARC','FILL','TRACK','PAD','REGION'), '存在不支持的布线图元 '+kind)


def inspect_files(paths):
    require(len(paths) in (2,3),'需要原版、接手版和可选候选版')
    boards = [Layout(Path(p)) for p in paths]
    return inspect_boards(boards)


def lock_geometry(board):
    # Compare the geometry covered by native locks, not primitive IDs or file order.
    from types import SimpleNamespace
    return copper(SimpleNamespace(pcb={key:r for key,r in board.pcb.items()
                                       if key[0] in ('LINE','VIA') and r.get('locked')}))


def part_inventory(board):
    parts = board.inventory()['parts']
    for item in parts.values():
        item['pads'].sort(key=lambda p:(p['pin'],p['layer'],p['xMm'],p['yMm'],p['net'] or ''))
    return parts


def inspect_boards(boards):
    require(len(boards) in (2,3),'需要原版、接手版和可选候选版')
    for board in boards:
        validate_layers(board)
        require(boards[0].edge.equals(board.edge),'板框不一致，请先核对板卡')
    items = [part_inventory(b) for b in boards]
    def diff(i,j):
        a,b = boards[i],boards[j]
        left,right = items[i],items[j]
        require(left.keys() & right.keys(),'无共同位号，请确认同一工程')
        parts = sorted(k for k in left.keys() | right.keys() if left.get(k)!=right.get(k))
        locked = changed(lock_geometry(a),lock_geometry(b))
        return sorted(set(changed(copper(a),copper(b))) | set(locked)),parts,locked
    locks,touched,locked = diff(0,1)
    edits,moved,relocked = diff(1,2) if len(boards)==3 else ([],[],[])
    conflicts = sorted(set(locks) & set(edits))
    collisions = sorted(set(touched) & set(moved))
    status = 'conflict' if conflicts or collisions else 'no_overlap'
    # A second edit is a rollback only if it restores the original geometry and locks.
    remaining,parts,_ = diff(0,2) if conflicts or collisions else ([],[],[])
    return dict(status=status if len(boards)==3 else 'baseline',
                scope='routing_and_component_inventory_only',sha256=[b.digest for b in boards],
                reverted=sorted(set(conflicts)-set(remaining)),revertedParts=sorted(set(collisions)-set(parts)),
                protectionLockChanges=locked,candidateLockChanges=relocked,
                protected=locks,changed=edits,conflicts=conflicts,protectedParts=touched,
                changedParts=moved,partConflicts=collisions)


def changed(before, after):
    # IDs can all change between native rebuilds. Compare unions in BoardKit's 0.0001 mm grid.
    (a,av),(b,bv) = before,after
    left,right = group_lines(a),group_lines(b)
    nets = {k[0] for k in left.keys() | right.keys()
            if k not in left or k not in right or not left[k].equals(right[k])}
    holes = Counter(map(tuple,av))
    holes.subtract(map(tuple,bv))
    nets.update(row[0] for row,count in holes.items() if count)
    return sorted(nets)


def protected(base, current):
    require(base.design==current.design and base.board.edge.equals(current.board.edge),
            '本轮仅接手相同设计与板框的布线改动')
    require(bill(base.folder/'BOM.csv')==bill(current.folder/'BOM.csv') and
            base.board.inventory()==current.board.inventory(), '物料、器件、锁定状态或焊盘变化')
    def rules(rev):
        return {key:row for key,row in rev.board.pcb.items() if key[0] in ('RULE','RULE_TEMPLATE','LAYER_PHYS')}
    require(rules(base)==rules(current), '规则或叠层变化，需单独确认')
    return sorted(set(changed(copper(base.board),copper(current.board))) |
                  set(changed(lock_geometry(base.board),lock_geometry(current.board))))


def verdict(locks, edits, same_parent):
    conflicts = sorted(set(locks) & set(edits))
    extra = sorted(set(edits)-{'V12'}-set(conflicts))
    reasons = []
    if conflicts:
        reasons.append('覆盖受保护网络：'+'、'.join(conflicts))
    if not same_parent:
        reasons.append('不是从接手版生成的副本')
    if extra:
        reasons.append('超出换边范围：'+'、'.join(extra))
    if 'V12' not in edits:
        reasons.append('未检出输入走线改动')
    return dict(changed=edits,conflicts=conflicts,sameParent=same_parent,reasons=reasons)


def propose(base,current,limits,plug):
    require(0<plug<=10000 and isfinite(plug),'需要插拔高度')
    require(not current.board.parts['J1']['locked'] and not current.board.parts['J1']['grouped'],'J1 已锁定或成组')
    side = 'left' if current.board.parts['J1']['xMm']<current.design['size'][0]/2 else 'right'
    inlet.constraints(dict(side=side,plugMm=plug),limits)
    locks = protected(base,current)
    require('V12' not in locks,'输入走线已被修改，换边会覆盖 V12，需另行决策')
    proposal,_,route = inlet.preview(current.folder,limits)
    require(proposal['baseArchive']==current.sha, '接手版本已改变')
    planned = route['lines'],[[*v,route['drill'],route['via']] for v in route['vias']]
    edits = changed(copper(current.board),planned)
    require(edits==['V12'], '规划改动超出 V12 或没有改动')
    binding = dict(base=base.sha,current=current.sha,protected=locks,limits=limits,plugMm=plug,
                   proposal=proposal,implementation=digest(implementation()))
    return dict(binding,planId=digest(binding))


def evaluate(current, candidate, plan):
    require(current.sha==plan['current'],'接手版不匹配')
    result = verdict(plan['protected'],changed(copper(current.board),copper(candidate.board)),
                     candidate.report.get('parentArchiveSha256')==current.sha)
    if changed(lock_geometry(current.board),lock_geometry(candidate.board)):
        result['reasons'].append('原生线孔锁定状态变化')
    if not result['reasons']:
        try:
            require(load(candidate.folder/'inlet-plan.json')==plan['proposal'],'副本与预览不符')
            result['retained'] = inlet.retained(current.folder,candidate.folder,plan['proposal'],plan['limits'])
        except (ValueError,KeyError,TypeError,OSError,BadZipFile) as exc:
            result['reasons'].append('换边复验失败：'+str(exc))
    result['status'] = 'blocked' if result['reasons'] else 'verified'
    return result


def resume(base, current, plan, approval):
    require(approval==plan['planId'],'方案已变化，请重新预览后在本机确认')
    if 'capture' in current.report:
        from .desk_capture import check_live
        check_live(current)
    outcome = inlet.execute(current.folder,plan['proposal'],plan['limits'])
    if 'capture' in current.report:
        check_live(current)
    updated = Revision.read(outcome['folder'])
    require(Revision.read(base.folder.name).sha==base.sha and Revision.read(current.folder.name).sha==current.sha,
            '改版期间输入版本变化，请重新核对')
    result = evaluate(current,updated,plan)
    require(result['status']=='verified','接手保护未通过：'+'；'.join(result['reasons']))
    return updated,result,outcome


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1]==['capture']:
        from .desk_capture import main as capture
        return capture(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    if argv[:1]==['inspect']:
        parser.add_argument('files',nargs='+',metavar='PCB',help='原版、接手版和可选候选版 .epcb2，只读比对线孔和器件')
        try:
            result = inspect_files(parser.parse_args(argv[1:]).files)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return 2 if result['status']=='conflict' else 0
        except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
            parser.exit(1,str(exc)+'\n')
    parser.add_argument('base',help='手定前的已验收归档编号')
    parser.add_argument('current',help='接手时的已验收归档编号')
    parser.add_argument('--fixture',action='store_true',required=True,help='采用合成试题：右侧 24 mm 净空、19 mm 插拔、7 × 6 mm 包络')
    parser.add_argument('--reach',type=float,default=76,help='试题线束允许位移 mm')
    parser.add_argument('--candidate',action='append',default=[],help='核对既有换边副本，可重复')
    parser.add_argument('--build',metavar='PLAN_ID',help='本机明确批准后从接手版新建试验副本')
    parser.add_argument('--report',action='store_true',help='生成离线对照页')
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            base,current = Revision.read(args.base),Revision.read(args.current)
            plan = propose(base,current,dict(side='right',reachMm=args.reach,freeMm=24,plugWidthMm=7,plugDepthMm=6),19)
            require(not args.report or args.candidate or args.build,'报告至少需要一个候选')
            candidates = [Revision.read(name) for name in args.candidate]
            checks = [evaluate(current,c,plan) for c in candidates]
            response = dict(status='preview',plan=plan)
            if args.build:
                new,check,outcome = resume(base,current,plan,args.build)
                candidates.append(new)
                checks.append(check)
                response.update(status='verified',output=outcome)
            elif checks:
                response['status'] = 'reviewed'
            response['candidates'] = [dict(run=c.folder.name,sha256=c.sha,**check) for c,check in zip(candidates,checks)]
            if args.report:
                from .handoff_report import render
                response['page'] = str(render(base,current,candidates,response))
        print(json.dumps(response,ensure_ascii=False,allow_nan=False,indent=2))
        return 2 if checks and all(c['status']=='blocked' for c in checks) else 0
    except (ValueError,TypeError,KeyError,IndexError,RuntimeError,OSError,BadZipFile) as exc:
        parser.exit(1,str(exc)+'\n')


if __name__=='__main__':
    sys.exit(main())
