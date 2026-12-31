"""Read structured, read-only PCB context from a saved EasyEDA project."""
import json
import math
from pathlib import Path
from ..core.values import MIL_MM
from ..easyeda.board import board_outline, place_geometry, rectangle_corners, xy
from shapely.geometry import Point
from ..workspace.project import observation_snapshot


def _bbox(points):
    points = [(x, y) for x, y in points if isinstance(x, (int, float)) and isinstance(y, (int, float))]
    if not points:
        return None
    xs, ys = zip(*points)
    return [min(xs), min(ys), max(xs), max(ys)]


def rounded_bounds(cx, cy, shape, angle):
    """Support of a rotated inner rectangle plus the corner disk, in native mil."""
    w, h = shape['width'] / 2, shape['height'] / 2
    percent = shape['radius']
    if type(percent) not in (int, float) or not 0 <= percent <= 100:
        raise ValueError('无效的圆角比例')
    radius = min(w, h) * percent / 100
    c, s = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    dx = (w-radius)*c + (h-radius)*s + radius
    dy = (w-radius)*s + (h-radius)*c + radius
    return [cx-dx, cy-dy, cx+dx, cy+dy]


def _path_points(path):
    """Extract endpoints/control points from the native flat path representation."""
    if path and path[0] == 'R':
        return rectangle_corners(path)
    points = []
    index = 0
    while index < len(path):
        if isinstance(path[index], str):
            index += 1
            continue
        if index + 1 < len(path) and isinstance(path[index], (int, float)) and isinstance(path[index + 1], (int, float)):
            points.append((path[index], path[index + 1]))
            index += 2
        else:
            index += 1
    return points


def _component_outline(master):
    paths = []
    for (kind, _), row in master.items():
        if row.get('layerId') != 48 or kind not in ('POLY', 'FILL'):
            continue
        source = row.get('path') or []
        for path in source if kind == 'FILL' else [source]:
            paths.append(path)
    return paths


def footprint_hole(ref, part, ident, fill):
    """Only the verified single circular multilayer cutout representation."""
    obj = dict(kind='hole', id=f'{part["id"]}:{ident}', parentId=part['id'], ref=ref,
               primitiveType='FILL', layer=12, net=None, locked=part['locked'], bbox=None,
               holeShape='unknown')
    paths = fill.get('path')
    if (fill.get('fillStyle') != 'SOLID' or fill.get('isBridgingCopper') is not False
            or fill.get('netName') or fill.get('networkList') or part['layer'] not in (1, 2)
            or not isinstance(paths, list) or len(paths) != 1 or not isinstance(paths[0], list)
            or len(paths[0]) != 4 or paths[0][0] != 'CIRCLE'):
        return obj
    a, b, r = paths[0][1:]
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (a,b,r)) or r <= 0:
        return obj
    p = place_geometry(Point(xy(a,b)), part)
    x, y = p.x/MIL_MM, -p.y/MIL_MM
    return dict(obj, holeShape='round', x=x, y=y, diameter=2*r, holeDiameter=2*r,
                plated=False, bbox=[x-r,y-r,x+r,y+r])


def saved_evidence(rules, stack, pours, resolved):
    """Whole-document saved records. Never infer the effective DRC rule or rebuild state."""
    definitions = {obj['id'] for obj in pours}
    records = {obj['pourId'] for obj in resolved}
    missing = {}
    for row in stack:
        gaps = [key for key in ('zIndex', 'thickness', 'permittivity', 'lossTangent')
                if row.get(key) is None or (key == 'thickness' and row[key] == 0)]
        if gaps:
            missing[str(row['id'])] = gaps
    gaps = []
    seen = set()
    for rule in rules:
        kind = rule.get('ruleType')
        if kind not in ('TRACK', 'RADIUS', 'SAFE'):
            continue
        seen.add(kind)
        ctx = rule.get('ruleContext') or {}
        prefix = kind + '/' + str(rule['ruleName'])
        if kind == 'RADIUS':
            gaps.extend(prefix + '/' + key for key in ('minRadius', 'defRadius', 'maxRadius',
                        'minInner', 'defInner', 'maxInner') if ctx.get(key) is None)
            continue
        rows = ((ctx.get('track') or {}).get('content') if kind == 'TRACK'
                else ctx.get('safeSpacing'))
        if not rows:
            gaps.append(prefix + '/rows')
        fields = ('layerId', 'stroMin', 'stroDef', 'stroMax') if kind == 'TRACK' else ('layerId', 'content')
        for i, row in enumerate(rows or []):
            gaps.extend(f'{prefix}/{i}/{key}' for key in fields
                        if row.get(key) is None or (key == 'content' and not row[key]))
    return dict(scope='saved_document', freshness='unknown', electricalConnectivityVerified=False,
                nativeRebuildVerified=False, missingResolvedIds=sorted(definitions - records),
                orphanResolvedIds=sorted(records - definitions), missingPhysicalFields=missing,
                physicalRecordCount=len(stack), missingRuleFields=sorted({'TRACK', 'RADIUS', 'SAFE'} - seen) + gaps,
                effectiveRulePriority='unknown')


def _length_screen(group, rules, selectors, lengths):
    """Only the named EQ_LEN_GRP encoding checked on 4.1.128. No effective-rule inference."""
    family = 'NET_LENGTH_TOLERANCE'
    matches = [s for s in selectors if s.get('ruleSelect') == ['EQ_LEN_GRP', group['name']]]
    if not matches:
        return
    keys = matches[0].get('ruleKeyValue')
    if len(matches) == 1 and isinstance(keys, dict) and family not in keys:
        return
    screen = group['lengthScreen'] = dict(status='unknown', effectiveLimits='unknown')
    if len(matches) != 1 or not isinstance(keys, dict):
        return
    binding = keys.get(family)
    if (not isinstance(binding, list) or len(binding) != 2 or binding[1] is not None
            or not isinstance(binding[0], str) or not binding[0].strip()):
        return
    screen['ruleName'] = binding[0]
    candidates = [r for r in rules if r.get('ruleType') == family and r.get('ruleName') == binding[0]]
    if len(candidates) != 1 or candidates[0].get('ruleState') != 'NORMAL':
        return
    ctx = candidates[0].get('ruleContext')
    if not isinstance(ctx, dict) or ctx.get('unit') != 'mm':
        return
    # The saved value is mil even with mm display units, verified against native readback.
    value = ctx.get('netLengthTolerance')
    if type(value) not in (float, int) or not 0 < value < math.inf:
        return
    screen['savedToleranceMil'] = value
    if len(group['nets']) < 2 or not all(lengths.get(net) for net in group['nets']):
        return
    totals = {net: math.fsum(lengths[net]) for net in group['nets']}
    spread = max(totals.values()) - min(totals.values())
    screen.update(status='line_sum_only', lineSumMil=totals, spreadMil=spread,
                  aboveSavedTolerance=None if abs(spread-value) <= .0001 else spread > value)


def _pair_reference(pair, rules, selectors, lengths):
    """Only the empty DIFF_PAIR selector observed in native 4.1.128 replays."""
    family = 'DIFFER_ENTAIL'
    selected = [s for s in selectors if s.get('ruleSelect') == ['DIFF_PAIR', pair['name']]]
    if not selected:
        return
    screen = pair['defaultReference'] = dict(status='unknown', effectiveLimits='unknown')
    if not pair['unambiguousPolarity'] or len(selected) != 1:
        return
    nets = pair['positive'] + pair['negative']
    for net in nets:
        members = [s for s in selectors if s.get('ruleSelect') == ['NET', net]]
        if len(members) > 1:
            return
        selected.extend(members)
    if any(s.get('ruleKeyValue') != {} or s.get('parent') is not None for s in selected):
        return
    defaults = [r for r in rules if r.get('ruleType') == family and r.get('ruleState') == 'DEFAULT']
    if len(defaults) != 1:
        return
    rule = defaults[0]
    name, ctx = rule.get('ruleName'), rule.get('ruleContext')
    if not isinstance(name, str) or not name.strip() or not isinstance(ctx, dict):
        return
    if sum(r.get('ruleType') == family and r.get('ruleName') == name for r in rules) != 1:
        return
    if ctx.get('unit') != 'mm' or ctx.get('toleranceUnit') != 'mm':
        return
    # Display units are mm. The saved tolerance is in mil on the verified fixtures.
    value = ctx.get('differPairLenTolerMax')
    if type(value) not in (int, float) or not 0 < value < math.inf:
        return
    screen.update(ruleName=name, savedDefaultMil=value)
    if not all(lengths.get(n) for n in nets):
        return
    totals = {n: math.fsum(lengths[n]) for n in nets}
    if not all(0 < v < math.inf for v in totals.values()):
        return
    spread = abs(totals[nets[0]] - totals[nets[1]])
    screen.update(status='line_sum_only', lineSumMil=totals, spreadMil=spread,
                  aboveDefault=None if abs(spread-value) <= .0001 else spread > value)


def saved_memberships(records, rules=(), selectors=(), objects=()):
    """Index NET records, independently of selectors or inferred naming conventions."""
    pairs, groups = {}, {}
    seen = set()
    for net, row in records:
        pair = row.get('differentialName')
        group = row.get('equalLengthGroupName')
        if not all(v is None or isinstance(v, str) for v in (pair, group)):
            raise ValueError('网络分组名称无效')
        if not pair and not group:
            continue
        if not isinstance(net, str) or not net.strip() or net in seen:
            raise ValueError('分组网络名称为空或重复')
        seen.add(net)
        if pair:
            role = row.get('isPositiveNet')
            key = 'positive' if role is True else 'negative' if role is False else 'unknown'
            members = pairs.setdefault(pair, dict(positive=[], negative=[], unknown=[]))
            members[key].append(net)
        if group:
            groups.setdefault(group, []).append(net)
    differential = []
    for name, members in sorted(pairs.items()):
        complete = len(members['positive']) == len(members['negative']) == 1 and not members['unknown']
        differential.append(dict(name=name, unambiguousPolarity=complete,
                                 **{k: sorted(v) for k, v in members.items()}))
    equal = [dict(name=k, nets=sorted(v)) for k, v in sorted(groups.items())]
    if equal or differential:
        lengths = {}
        for obj in objects:
            if obj['kind'] == 'trace':
                lengths.setdefault(obj['net'], []).append(math.dist(obj['start'], obj['end']))
        for pair in differential:
            _pair_reference(pair, rules, selectors, lengths)
        for group in equal:
            _length_screen(group, rules, selectors, lengths)
    return dict(source='saved_NET_records', differentialPairs=differential,
                equalLengthGroups=equal,
                effectiveLimits='unknown')


def extract(project: Path, pcb_id: str = '') -> dict:
    """Extract the selected saved board in native mil coordinates, without writes."""
    project = Path(project).absolute()
    inventory, summary, board = observation_snapshot(project, geometry_only=True)
    native_id = board.pcb['DOCHEAD', None]['uuid']
    if pcb_id and pcb_id != native_id:
        raise ValueError('PCB ID 与工程内唯一板卡不匹配')
    attrs = {}
    padnets = {}
    for (kind, ident), row in board.pcb.items():
        if kind == 'ATTR' and row.get('key') in ('Footprint', 'Designator'):
            attrs.setdefault(row.get('parentId'), {})[row['key']] = row.get('value')
        elif kind == 'PAD_NET':
            _, parent, number, pad_id = json.loads(ident)
            padnets[parent, pad_id] = (str(number), row.get('padNet') or '')

    objects = []
    component_refs = {}
    for ref, part in board.parts.items():
        component_refs[part['id']] = ref
        master = board.footprints[part['footprint']]
        outline_paths = _component_outline(master)
        outline_points = [point for path in outline_paths for point in _path_points(path)]
        # Layout transformation is the established native top view to internal reflected mm transform.
        from shapely import affinity
        transformed = []
        for x, y in outline_points:
            x_mm, y_mm = xy(x, y)
            if part['layer'] == 2:
                y_mm = -y_mm
            x_mm, y_mm = affinity.rotate(Point(x_mm, y_mm), -part['angle'], origin=(0, 0)).coords[0]
            transformed.append((x_mm / MIL_MM + part['xMm'] / MIL_MM,
                                -(y_mm / MIL_MM + part['yMm'] / MIL_MM)))
        objects.append(dict(kind='component', id=part['id'], ref=ref, bbox=_bbox(transformed),
                            net=None, x=part['xMm'] / MIL_MM, y=-part['yMm'] / MIL_MM,
                            angle=part['angle'], layer=part['layer'], locked=part['locked'], grouped=part['grouped'],
                            footprintId=part['footprint'], outlinePaths=outline_paths,
                            outlineAvailable=bool(outline_paths)))
        primitives = {row[0]: row for row in board.pad_primitives(part)}
        for (kind, pad_id), pad in master.items():
            if kind == 'FILL' and pad.get('layerId') == 12:
                objects.append(footprint_hole(ref, part, pad_id, pad))
            if kind != 'PAD':
                continue
            net_key = part['id'], pad_id
            if net_key not in padnets:
                raise ValueError(f'焊盘网络映射缺失 {ref}.{pad.get("num", "?")}')
            pin, net = padnets[net_key]
            pin = pin or str(pad.get('num') or '')
            _, _, _, layer, shape = primitives[pad_id]
            # The extraction contract uses the CLI/native top-view Y-up axis. Layout geometry
            # is evaluated in reflected millimetres, so reflect the complete pad geometry here.
            shape = affinity.scale(shape, xfact=1, yfact=-1, origin=(0, 0))
            x, y = shape.centroid.x / MIL_MM, shape.centroid.y / MIL_MM
            min_x, min_y, max_x, max_y = shape.bounds
            bounds = [min_x/MIL_MM, min_y/MIL_MM, max_x/MIL_MM, max_y/MIL_MM]
            local = pad['defaultPad']
            if local['padType'] == 'RECT' and local.get('radius'):
                angle = part['angle'] + (-1 if part['layer'] == 2 else 1) * pad['padAngle']
                if angle % 90:
                    bounds = rounded_bounds(x, y, local, angle)
            objects.append(dict(kind='pad', id=f'{part["id"]}:{pad_id}', parentId=part['id'], padId=pad_id,
                                ref=ref, pin=pin, bbox=bounds,
                                net=net, x=x, y=y, layer=layer,
                                locked=bool(part['locked'] or pad.get('locked', False)),
                                shape=pad.get('defaultPad'), angle=pad.get('padAngle')))

    for (kind, ident), row in board.pcb.items():
        if kind == 'COMPONENT':
            continue
        layer = row.get('layerId')
        net = row.get('netName') or None
        locked = bool(row.get('locked', False))
        obj = dict(kind=None, id=str(ident), bbox=None, net=net,
                   x=None, y=None, layer=layer, locked=locked)
        if kind == 'LINE':
            if row.get('groupId'):
                obj['grouped'] = True
            obj.update(kind='trace', start=[row['startX'], row['startY']], end=[row['endX'], row['endY']], width=row['width'])
            obj['bbox'] = _bbox([(row['startX']-row['width']/2,row['startY']-row['width']/2),
                                 (row['startX']+row['width']/2,row['startY']+row['width']/2),
                                 (row['endX']-row['width']/2,row['endY']-row['width']/2),
                                 (row['endX']+row['width']/2,row['endY']+row['width']/2)])
        elif kind == 'VIA':
            x, y, diameter = row['centerX'], row['centerY'], row['viaDiameter']
            obj.update(kind='via', x=x, y=y, diameter=diameter, holeDiameter=row.get('holeDiameter'),
                       viaType=row.get('viaType'))
            obj['bbox'] = [x-diameter/2, y-diameter/2, x+diameter/2, y+diameter/2]
        elif kind == 'PAD':
            x, y = row.get('centerX'), row.get('centerY')
            shape = row.get('defaultPad') or {}
            width, height = shape.get('width'), shape.get('height')
            obj.update(kind='hole', x=x, y=y, diameter=width, holeDiameter=row['hole']['width'],
                       holeShape='round', plated=row['plated'], primitiveType='PAD')
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and isinstance(width, (int, float)):
                width = width / 2
                height = (height if isinstance(height, (int, float)) else shape['width']) / 2
                obj['bbox'] = [x-width, y-height, x+width, y+height]
        elif kind in ('POLY', 'FILL', 'REGION', 'POUR'):
            paths = row.get('path') or []
            if kind == 'POLY':
                paths = [paths]
            obj['primitiveType'] = kind
            obj.update(kind='outline' if kind == 'POLY' and layer == 11 else
                       'constraint' if kind == 'REGION' else 'copper', paths=paths)
            if kind == 'FILL':
                obj.update(fillStyle=row['fillStyle'], width=row['width'],
                           isBridgingCopper=row['isBridgingCopper'])
            if kind == 'POUR':
                obj.update(keepIsland=row.get('keepIsland'), pourType=row.get('pourType'), order=row.get('order'))
            if kind == 'REGION':
                obj.update(regionType=row['regionType'], name=row.get('name'), prohibitType=row.get('prohibitType'))
            if obj['kind'] == 'outline' or kind == 'POUR':
                # A pour path bounds a definition, not its actual filled copper.
                def bounds_points(path):
                    if path and path[0] == 'R':
                        board_outline(path)  # validate angle, dimensions and radius
                        return rectangle_corners([*path[:6], 0])
                    return _path_points(path)
                obj['bbox'] = _bbox([point for path in paths for point in bounds_points(path)])
            else:
                obj['bbox'] = _bbox([point for path in paths for point in _path_points(path)])
        elif kind == 'STRING':
            obj.update(kind='string', text=row.get('text'), x=row.get('x'), y=row.get('y'),
                       rotation=row.get('angle'), fontSize=row.get('fontSize'),
                       fontFamily=row.get('fontFamily'), origin=row.get('origin'),
                       reverse=row.get('reverse'), mirror=row.get('mirror'),
                       expansion=row.get('expansion'), strokeWidth=row.get('strokeWidth'))
        elif kind == 'POURED':
            pour_id = json.loads(ident)[1]
            source = board.pcb.get(('POUR', pour_id), {})
            fills = row.get('pourFill') or []
            fill_objects = []
            for fill in fills:
                paths = fill.get('path') or []
                if paths and all(isinstance(value, (int, float, str)) for value in paths):
                    paths = [paths]
                fill_objects.append(dict(id=fill.get('id'), fill=fill.get('fill'),
                                         lineWidth=fill.get('strokeWidth'), paths=paths))
            obj.update(kind='poured', pourId=pour_id, layer=source.get('layerId'),
                       net=source.get('netName') or None, fillObjectCount=len(fill_objects),
                       filledPolygonCount=sum(fill.get('fill') is True for fill in fill_objects),
                       nonFilledPathCount=sum(fill.get('fill') is False for fill in fill_objects),
                       fills=fill_objects)
        else:
            obj['kind'] = kind.lower()
            for key in ('centerX', 'centerY', 'startX', 'startY', 'endX', 'endY'):
                if key in row:
                    obj[key] = row[key]
        objects.append(obj)

    layers = [dict(id=json.loads(ident)[1], name=row.get('layerName'), type=row.get('layerType'),
                   use=row.get('use'), locked=row.get('locked'))
              for (kind, ident), row in board.pcb.items() if kind == 'LAYER']
    layer_stack = [dict(id=json.loads(ident)[1], zIndex=row.get('zIndex'), material=row.get('material'),
                        thickness=row.get('thickness'), permittivity=row.get('permittivity'),
                        lossTangent=row.get('lossTangent'), keepIsland=row.get('isKeepIsland'))
                   for (kind, ident), row in board.pcb.items() if kind == 'LAYER_PHYS']
    layer_stack.sort(key=lambda row: (row['zIndex'] is None, row['zIndex'] or 0, row['id']))
    rules, selectors = [], []
    for (kind, ident), row in board.pcb.items():
        if kind == 'RULE':
            _, family, name = json.loads(ident)
            rules.append(dict(row, ruleType=family, ruleName=name))
        elif kind == 'RULE_SELECTOR':
            tag, selection = json.loads(ident)
            if tag != kind:
                raise ValueError('规则选择器 ID 不匹配')
            selectors.append(dict(row, ruleSelect=selection))
        elif kind == 'RULE_TEMPLATE':
            rules.append(dict(row, ruleType=kind, ruleName=row.get('name')))
    nets = sorted({row['padNet'] for (kind, _), row in board.pcb.items()
                   if kind == 'PAD_NET' and row.get('padNet')})
    net_records = [(json.loads(ident)[1], row) for (kind, ident), row in board.pcb.items() if kind == 'NET']
    unconnected_pads = []
    for ref, part in board.parts.items():
        master = board.footprints[part['footprint']]
        for (kind, pad_id), pad in master.items():
            if kind == 'PAD' and not (padnets.get((part['id'], pad_id), ('', ''))[1] or '').strip():
                unconnected_pads.append(dict(componentId=part['id'], ref=ref, padId=pad_id,
                                             pin=str(pad.get('num') or '')))
    bounds = summary['boardBoundsMm']
    bounds_native = [bounds[0], -bounds[3], bounds[2], -bounds[1]]
    copper_ids = [row['id'] for row in layers if row['use'] and row['type'] in ('TOP', 'BOTTOM', 'SIGNAL')]
    for obj in objects:
        if obj['kind'] == 'via' and len(copper_ids) > 2:
            obj['unusedInnerLayers'] = board.pcb['VIA', obj['id']].get('unusedInnerLayers')
        if obj.get('primitiveType') == 'POLY' and obj['kind'] == 'copper' and obj['layer'] not in copper_ids:
            obj['kind'] = 'graphic'
    pour_objects = [obj for obj in objects if obj.get('primitiveType') == 'POUR']
    poured_objects = [obj for obj in objects if obj['kind'] == 'poured']
    head = board.pcb['DOCHEAD', None]
    identity = dict(boardId=inventory['boardId'], sheetId=inventory['sheetId'],
                    schematicId=inventory['schematicId'],
                    projectUuid=None, pcbId=native_id, savedEditorVersion=head.get('editVersion'),
                    savedUpdateTime=head.get('updateTime'), liveCliVersion=None,
                    source='saved_folder', session='no_live_session')
    if 'sheetIds' in inventory:
        identity['sheetIds'] = inventory['sheetIds']
    return dict(identity=identity, pcbId=native_id, pcbSha256=board.digest, sourceSha256=board.digest,
                units='mil', coordinates=dict(origin='native PCB origin', xAxis='right', yAxis='up',
                                              source='EPCB2 raw coordinates', milToMm=MIL_MM),
                boardBounds=bounds_native, boardBoundsUnits='mm', layers=layers,
                layerStack=dict(source='saved LAYER_PHYS records', thicknessUnit='unknown',
                                physicalRecords=layer_stack, completeness='saved-records-only'),
                copperLayers=copper_ids,
                savedEvidence=saved_evidence(rules, layer_stack, pour_objects, poured_objects),
                rules=rules, ruleSelectors=selectors, excludedPanelCount=inventory['excludedPanelCount'], nativeChecks=None, nets=nets,
                netMemberships=saved_memberships(net_records, rules, selectors, objects),
                netClasses=[dict(net=name, savedType=row.get('netType')) for name, row in net_records
                            if name and row.get('netType')],
                netInventory=dict(netObjectCount=len(net_records), namedNetCount=len(nets),
                                  unnamedNetObjectCount=sum(not str(name or '').strip()
                                                            for name, _ in net_records),
                                  unconnectedPadCount=len(unconnected_pads), unconnectedPads=unconnected_pads),
                copperState=dict(pourDefinitionCount=len(pour_objects), resolvedPourRecordCount=len(poured_objects),
                                 resolvedFillObjectCount=sum(obj['fillObjectCount'] for obj in poured_objects),
                                 filledPolygonCount=sum(obj['filledPolygonCount'] for obj in poured_objects),
                                 fillFreshness='saved_cache_status_unknown', nativeRebuildVerified=False,
                                 electricalConnectivityVerified=False),
                objects=objects,
                unknown=['native ERC/DRC status is not stored in the PCB document',
                         'saved POURED records do not establish when fills were rebuilt or whether intended electrical connectivity is complete'])
