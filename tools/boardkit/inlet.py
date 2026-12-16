'''Move the vertical DC inlet on a verified BoardKit copy, retaining the entire breakout.'''
from copy import deepcopy
from math import dist, isfinite
from shutil import copyfile

from shapely.geometry import box

from .delivery import Layout, bill, check_spacing, copper, deliver, snapshot, verify_pads
from .design import breakout_rows, connections, require
from .fabrication import integrity
from .native import Job, load, save
from .operations import checked_run
from .router import MIL, Router, RouteError
from .wish import digest
from pcb_layout import at_position
from pcb_spacing import body, inspect


def constraints(facts,requirements):
    required = {'side','freeMm','reachMm','plugWidthMm','plugDepthMm'}
    require(isinstance(requirements,dict) and requirements.keys()==required,'请提供新侧、净空、线束可达位移和插头平面包络')
    require(requirements['side'] in ('left','right') and requirements['side']!=facts['side'],'请选择另一侧')
    for k in required-{'side'}:
        value = requirements[k]
        require(type(value) in (float,int) and 0<value<=10000 and isfinite(value),'无效尺寸 '+k)
    require(requirements['freeMm']>=facts['plugMm'],'新侧净空不足以垂直插拔')


def envelope(board,part,limits):
    # The specified sweep is centred on the housing, not on the off-centre hole row.
    housing = body(board.footprints[part['footprint']],part)
    x,y = housing.envelope.centroid.coords[0]
    w,h = limits['plugWidthMm']/2,limits['plugDepthMm']/2
    sweep = box(x-w,y-h,x+w,y+h)
    require(sweep.covers(housing),'线束包络小于插座本体')
    if not board.edge.contains_properly(sweep):
        return None
    gap = sweep.distance(board.edge.boundary)
    for ref,other in board.parts.items():
        if ref=='J1':
            continue
        obstacle = body(board.footprints[other['footprint']],other)
        gap = min(gap,sweep.distance(obstacle),*(sweep.distance(pad) for *_,pad in board.pads(other)))
    if gap<=0:
        return None
    return dict(boundsMm=[round(t,4) for t in sweep.bounds],gapMm=round(gap,4))


def positions(data,board,limits):
    width,_ = data['size']
    old = data['parts']['J1'][2:4]
    part = board.parts['J1']
    require(part['angle']==0 and data['parts']['J1'][0]=='ph2' and connections(data)['J1']=={'1':'V12','2':'GND'},
            '仅支持固定脚序的顶插 J1')
    choices = []
    # Search the strip above the vertical breakout, leaving space for polarity and voltage legends.
    for inset in (5.5,5,4.5,4):
        x = width-inset if limits['side']=='right' else inset
        for y in (5.75,6.25,6.75):
            point = [x,y]
            reach = dist(old,point)
            if reach>limits['reachMm']:
                continue
            target = at_position(part,x-old[0],y-old[1],0)
            spacing = inspect(board,'J1',target,limits=data.get('bodyGaps'))
            if spacing['status']!='clear':
                continue
            sweep = envelope(board,target,limits)
            if not sweep:
                continue
            impact = board.impact('J1',target)
            if impact['conflicts'] or any(c['net']!='V12' for c in impact['lostContacts']):
                continue
            choices.append(dict(target=point,displacementMm=round(reach,4),sweep=sweep,closest=spacing['limiting']))
    require(choices,'未找到线束可达、包络与封装净距合格的候选位置')
    return sorted(choices,key=lambda v:(-v['sweep']['gapMm'],v['displacementMm']))


def relocate(data,point):
    changed = deepcopy(data)
    x,y = point
    changed['parts']['J1'][2:4] = point
    changed['refs']['J1'] = [x+(1.5 if x>data['size'][0]/2 else -1.5),y+2.9]
    for mark in changed['terminalMarks']:
        if mark[0]=='J1':
            mark[4:] = [x+(1 if mark[1]=='1' else -1),round(y-3.6,4)]
    legend, = [m for m in changed['legends'] if m[0]=='12V IN']
    legend[1:3] = [x,round(y-4.8,4)]
    return changed


def labels(board,data,changed):
    def coords(design):
        loc = {text:row[:2] for text,*row in design['legends'] if text=='12V IN'}
        loc.update({t:[x,y] for ref,_,_,t,x,y in design['terminalMarks'] if ref=='J1'})
        require(loc.keys()=={'12V IN','+','-'},'入口丝印不完整')
        return loc
    after = coords(changed)
    result = []
    for text,before in coords(data).items():
        hits = [i for (kind,i),m in board.pcb.items() if kind=='STRING' and m['text']==text and m['layerId']==3
                and not m['locked'] and dist([m['x']*MIL,-m['y']*MIL],before)<.00001]
        require(len(hits)==1,'找不到唯一的入口标记 '+text)
        result.append(dict(id=hits[0],text=text,before=before,after=after[text]))
    return result


def line_ids(board):
    result = {}
    for (kind,ident),row in board.pcb.items():
        if kind=='LINE' and row['netName']=='V12':
            require(not row['locked'] and not row['groupId'] and row['layerId']==1,'输入线锁定、成组或不在顶层')
            result[ident] = ['V12',1,*(round(row[k]*sign*MIL,4) for k,sign in
                              [('startX',1),('startY',-1),('endX',1),('endY',-1),('width',1)])]
    return result


def preview(folder,limits):
    data,board,previous,info = checked_run(folder)
    measured = load(folder/'verify.json')['all']
    verify_pads(board,measured)
    old = data['parts']['J1'][2:4]
    original = line_ids(board)
    require(sorted(original.values())==sorted(l for l in previous['lines'] if l[0]=='V12') and
            not any(v[0]=='V12' for v in previous['vias']),'原输入走线需要专项审查')
    for placement in positions(data,board,limits):
        point = placement['target']
        changed = relocate(data,point)
        actual = deepcopy(measured)
        for pad in actual['J1']['pads']:
            pad[2] += (point[0]-old[0])/MIL
            pad[3] -= (point[1]-old[1])/MIL
        try:
            route = Router(changed,actual).route(previous,['V12'])
        except RouteError:
            continue
        if route['vias']!=previous['vias'] or any(l[0]=='V12' and l[1]!=1 for l in route['lines']):
            continue
        remove = [i for i,line in original.items() if line not in route['lines']]
        add = [line for line in route['lines'] if line[0]=='V12' and line not in original.values()]
        require(remove and add and all(l[6]==data['widths']['V12'] for l in add),'输入支路变更不完整')
        change = dict(id=board.parts['J1']['id'],old=old,refAt=changed['refs']['J1'],remove=remove,add=add,
                      labels=labels(board,data,changed),**placement)
        power = [integrity(v['lines'],v['vias'])['nets']['V12'] for v in (previous,route)]
        summary = dict(before=power[0],after=power[1],baseArchive=info['archiveSha256'],
                       change=change,routeSha256=digest(route),designSha256=digest(changed))
        return summary,changed,route
    raise ValueError('保持其他网络与过孔不动时，未找到顶层 12 V 路径')


def compare(before,after,change,limits):
    require(before.footprints==after.footprints and before.parts.keys()==after.parts.keys(),'封装库或器件变化')
    require(before.parts['J1']['id']==after.parts['J1']['id']==change['id'],'J1 身份变化')
    expected = {('LINE',key) for key in change['remove']}
    require(before.pcb.keys()-after.pcb.keys()==expected,'移除了计划外图元')
    added = after.pcb.keys()-before.pcb.keys()
    lines = line_ids(after)
    require(all(k=='LINE' and i in lines for k,i in added) and
            sorted(lines[i] for _,i in added)==sorted(change['add']),'新增图元与输入支路不符')
    marks = {row['id']:row['after'] for row in change['labels']}
    moved = set()
    for key in before.pcb.keys() & after.pcb.keys():
        kind,ident = key
        old,new = before.pcb[key],after.pcb[key]
        allowed = set()
        point = None
        if kind=='DOCHEAD':
            allowed = {'client','version','updateTime','user','editVersion'}
        elif kind=='POURED':
            allowed = {'pourFill'}
        elif kind=='COMPONENT' and ident==change['id']:
            point = change['target']
        elif kind=='ATTR' and old['parentId']==change['id']:
            if old['key']=='Designator':
                point = change['refAt']
            elif not old['valueVisible'] and not old['keyVisible']:
                allowed = {'x','y'}
        elif kind=='STRING' and ident in marks:
            point = marks[ident]
        if point is not None:
            require(dist([new['x']*MIL,-new['y']*MIL],point)<.00001,'J1 或丝印位置错误')
            allowed = {'x','y'}
            moved.add(key)
        require(old==new or (allowed and old.keys()==new.keys() and all(old[k]==new[k] for k in old.keys()-allowed)),
                f'未授权图元变化 {kind} {ident}')
    require(len(moved)==5 and envelope(after,after.parts['J1'],limits)==change['sweep'],'入口标记或插拔包络不匹配')


def native_counts(before,after,change):
    # The editor can split a planned line into several copper primitives when saving.
    old,old_vias = copper(before)
    new,new_vias = copper(after)
    kept = len(old)-len(change['remove'])
    require(kept==len(new)-len(change['add']) and len(old_vias)==len(new_vias),'改版前后铜线或过孔数不符')
    return dict(lines=kept,otherLines=sum(l[0]!='V12' for l in new),vias=len(new_vias))


def retained(base,folder,proposal,limits):
    original,before,previous,source = checked_run(base)
    data,after,route,run = checked_run(folder)
    change = proposal['change']
    require(source['archiveSha256']==proposal['baseArchive'] and digest(route)==proposal['routeSha256']
            and digest(data)==proposal['designSha256'] and data==relocate(original,change['target']),'原件或已审设计已变化')
    require(source['files'].keys()==run['files'].keys() and all(run['files'][k]==v for k,v in source['files'].items()
            if not k.endswith(('.eprj3','.epcb2'))),'原理图或关联文件变化')
    require(bill(base/'BOM.csv')==bill(folder/'BOM.csv') and connections(original)==connections(data),'物料或网络变化')
    require(len(breakout_rows(data))==48 and (base/'pinout.csv').read_bytes()==(folder/'pinout.csv').read_bytes(),
            '48 脚位置、丝印或针序变化')
    require(run['sessionsClosed']==3 and run['stages']==['inlet','verify','reopen'] and
            run['checks']['rightOutside']==run['checks']['acuteOutside']==0,'改版复验不完整或出现异常折角')
    compare(before,after,change,limits)
    report = dict(rerouted=['V12'],**native_counts(before,after,change),positions=48,labels=48,
                  unchangedParts=len(data['parts'])-1,fromMm=change['old'],toMm=change['target'],
                  beforeMm=proposal['before']['lengthMm'],afterMm=proposal['after']['lengthMm'],sweep=change['sweep'])
    if 'retained' in run:
        expected = report
        if 'otherLines' not in run['retained']:
            # Early fixtures stored retained router segments. Verify those records without changing them.
            expected = dict(report,lines=len(previous['lines'])-len(change['remove']))
            expected.pop('otherLines')
        require(run['retained']==expected,'改版差异复验不符')
    return report


def execute(base,proposal,limits):
    from .report import render_report
    from .native import CLI
    doctor = CLI['cli']('doctor')
    require(doctor['connected'] and doctor['versionMatch'],'嘉立创未连接或版本不符')
    checked,data,route = preview(base,limits)
    require(checked==proposal,'改版预览已变化')
    source = load(base/'run.json')
    root = base/data['name']
    job = Job(data)
    print('改版副本',job.folder,flush=True)
    job.log.update(parentArchiveSha256=proposal['baseArchive'],editor=doctor['bridgeVersion'])
    try:
        files = snapshot(root)
        require(files==source['files'],'源工程变化')
        for name in files:
            dest = job.root/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            copyfile(root/name,dest)
        require(snapshot(job.root)==files,'改版副本起点不符')
        job.pair()
        before = Layout(job.pcb)
        require(before.digest==source['checks']['pcbSha256'] and before.pcb['DOCHEAD',None]['uuid']==job.ids['pcbId'],
                '副本板卡不一致')
        save(job.folder/'devices.json',dict(picks=load(base/'devices.json')['picks']))
        save(job.folder/'routing.json',route)
        save(job.folder/'inlet-plan.json',proposal)
        result = job.stage('inlet',change=proposal['change'])
        job.check_layout(result['all'])
        actual = Layout(job.pcb)
        compare(before,actual,proposal['change'],limits)
        verify_pads(actual,result['all'])
        job.log['placementSpacing'] = check_spacing(actual,data,job.folder/'placement-spacing.json')
        deliver(job,inlet=True)
        job.log['retained'] = retained(base,job.folder,proposal,limits)
        save(job.folder/'run.json',job.log)
        review = render_report(job.folder)
        require(snapshot(root)==files,'改版期间原版发生变化')
        return dict(folder=job.folder.name,review=review.parent.name,archiveSha256=job.log['archiveSha256'],
                    retained=job.log['retained'])
    except Exception as error:
        job.log.update(passed=False,error=str(error),sourceUnchanged=snapshot(root)==source['files'])
        save(job.folder/'run.json',job.log)
        raise
