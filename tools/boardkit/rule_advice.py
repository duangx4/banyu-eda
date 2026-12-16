'''Compare an archived native board with a named, local review profile. No editor writes.'''
from collections import defaultdict
from hashlib import sha256
from math import isfinite
import tomllib

from .design import analyze, connections, require
from .fabrication import integrity


FABRICATION = {'minTrackMm', 'minDrillMm', 'minAnnularRingMm', 'minSilkToMaskMm'}
FIELDS = {'board', 'source', 'minWidthMm', 'maxLengthMm', 'fabrication'}


def read_profile(raw, data):
    profile = tomllib.loads(raw.decode('utf-8-sig'))
    require(profile.keys() <= FIELDS, '规则输入含未知字段')
    require(profile.get('board') == data['name'], '规则要求的工程名与当前工程不符')
    source = profile.get('source')
    require(isinstance(source,str) and source.strip() and source.isprintable(), '请注明规则来源')
    nets = {n for pins in connections(data).values() for n in pins.values() if n}
    for field in ('minWidthMm','maxLengthMm','fabrication'):
        limits = profile.setdefault(field,{})
        valid = FABRICATION if field=='fabrication' else nets
        require(isinstance(limits,dict) and limits.keys() <= valid, '规则字段或网络无效 '+field)
        for name,value in limits.items():
            require(type(value) in (int,float) and 0 < value < float('inf'),
                    '规则值应为正的有限数值，单位 mm '+name)
    require(any(profile[k] for k in ('minWidthMm','maxLengthMm','fabrication')), '没有待核对的规则')
    return profile


def assess(data, profile, lines, vias, dfm):
    fab = profile['fabrication']
    tracks = defaultdict(list)
    for line in lines:
        tracks[line[0]].append(line)
    measured = integrity(lines,[v[:3] for v in vias])['nets'] if profile['maxLengthMm'] else {}
    rows, changes = [], []

    def check(field,scope,value,limit,**details):
        maximum = field == 'maxLengthMm'
        status = 'unknown'
        if value is not None and isfinite(value):
            meets_limit = value <= limit if maximum else value >= limit
            status = 'met' if meets_limit else 'conflict'
        rows.append(dict(field=field, scope=scope, actualMm=value, limitMm=limit, status=status,
                         comparison='<=' if maximum else '>=', **details))
        return status

    # A fabrication minimum applies to every routed net. Keep stricter per-net requirements.
    targets = set(profile['minWidthMm'])
    if 'minTrackMm' in fab:
        targets.update(tracks)
        if not tracks:
            check('minTrackMm','LINE',None,fab['minTrackMm'])
    for net in sorted(targets):
        values = [line[-1] for line in tracks[net]]
        limit = max(fab.get('minTrackMm',0),profile['minWidthMm'].get(net,0))
        affected = [dict(layer=layer,startMm=[x,y],endMm=[u,v],widthMm=width)
                    for _,layer,x,y,u,v,width in tracks[net] if width < limit]
        status = check('minWidthMm',net,min(values,default=None),limit,segments=len(values),
                       below=len(affected),affected=affected)
        if status == 'conflict':
            # A width edit reroutes the entire net. Never recommend narrowing a wider segment.
            target = max(limit,max(values),data.get('widths',{}).get(net,0))
            if .15 <= target <= 2:
                changes.append(dict(op='width',net=net,mm=target))
    for net,limit in sorted(profile['maxLengthMm'].items()):
        length = measured.get(net,{}).get('lengthMm')
        check('maxLengthMm',net,length,limit,segments=len(tracks[net]),
              excessMm=round(max(0,length-limit),4) if length is not None else None)

    for field in ('minDrillMm','minAnnularRingMm'):
        if field not in fab:
            continue
        if not vias:
            rows.append(dict(field=field,scope='VIA',status='notApplicable',limitMm=fab[field],count=0))
            continue
        value = min(drill if field=='minDrillMm' else round((diameter-drill)/2,5)
                    for *_,drill,diameter in vias)
        check(field,'VIA',value,fab[field],count=len(vias))
    if 'minSilkToMaskMm' in fab:
        check('minSilkToMaskMm','TOP',dfm.get('silkToMaskMm'),fab['minSilkToMaskMm'])
    states = {row['status'] for row in rows}
    status = 'review' if 'unknown' in states or 'met' not in states else 'met'
    if 'conflict' in states:
        status = 'conflict'
    return dict(status=status, checks=rows, suggestedChanges=changes)


def advise(box, raw, native):
    from .delivery import copper
    require(box.previous and box.original==box.data,'规则建议需要未变更的已验收工程')
    data = box.data
    profile = read_profile(raw,data)
    report, board = box.report, box.board
    lines,vias = copper(board)
    checks = report['checks']
    require(checks['pcbSha256']==board.digest and all(checks[k]==native[k] for k in ('erc','strictDrc','groups')),
            '原生检查与验收摘要不符')
    template = board.pcb.get(('RULE_TEMPLATE','RULE_TEMPLATE'),{}).get('name')
    budget = analyze(data)
    for net,rail in budget['rails'].items():
        rail.update(voltageV=data['rails'][net][0],capacityMa=data['rails'][net][1])
    return dict(schema='banyu.rules/v1',board=data['name'],profile=profile,profileSha256=sha256(raw).hexdigest(),
                pcbSha256=board.digest,archiveSha256=report['archiveSha256'],approved=False,applied=False,
                schematic=dict(budget,source='design.json',limitsV=data.get('limits',{})),
                native=dict(native,source='reopened/reopen.json',template=template),
                project=assess(data,profile,lines,vias,checks.get('dfm',{})),
                review=['线长按顶底层直线段累计，分支分别计入，未计过孔和铜皮。',
                        '按实际铜厚、叠层、负载、回流、允许压降和温升另核载流能力。',
                        '建议仅用于复核，变更需另行确认并在副本中重新布线、重开和检查。'])


def describe(advice):
    project = advice['project']
    labels = {'minWidthMm':'最小线宽','maxLengthMm':'总线长','minTrackMm':'走线宽度',
              'minDrillMm':'过孔孔径','minAnnularRingMm':'过孔环宽','minSilkToMaskMm':'顶层丝印到阻焊开窗净距'}
    status = {'conflict':'有冲突','met':'满足已列条件','review':'需复核'}[project['status']]
    result = ['项目规则'+status+'，未写入工程。依据 '+advice['profile']['source']]
    for item in project['checks']:
        if item['status'] in ('conflict','unknown'):
            measured = f"{item['actualMm']} mm" if item['actualMm'] is not None else '缺少数据'
            detail = f"，共 {item['below']} 段不足" if item.get('below') else ''
            if item.get('excessMm'):
                detail = f"，超出 {item['excessMm']} mm"
            result.append(f"{item['scope']} {labels[item['field']]} {measured}，要求 {item['comparison']} {item['limitMm']} mm{detail}")
    for change in project['suggestedChanges']:
        result.append(f"建议预览 {change['net']} 全网线宽 {change['mm']} mm，待确认。")
    return '\n'.join(result)
