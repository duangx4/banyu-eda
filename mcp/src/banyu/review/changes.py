"""Read-only comparison of two independently inventoried saved projects."""
from hashlib import sha256
import json
from pathlib import Path
import re

from ..core.values import canonical_zeros, require
from ..easyeda.board import split_record
from ..workspace import project as work

GROUPS = ('components', 'placement', 'footprints', 'pinNets', 'outline', 'holes',
          'traces', 'vias', 'rules', 'schematic', 'bom', 'copper', 'other')
LIMIT = 100
POLICY = dict(applied=False, fabricationApproved=False, authorization='not_evaluated')


def _group(kind, row):
    if kind == 'ATTR':
        if row.get('key') == 'Footprint':
            return 'footprints'
        if row.get('key') in ('Value', 'Manufacturer', 'Manufacturer Part', 'Supplier Part'):
            return 'bom'
        return 'components'
    if kind == 'POLY' and row.get('layerId') == 11:
        return 'outline'
    if kind.startswith('RULE') or kind == 'REGION':
        return 'rules'
    return {'COMPONENT': 'placement', 'PAD_NET': 'pinNets', 'NET': 'pinNets', 'PAD': 'holes',
            'LINE': 'traces', 'VIA': 'vias'}.get(kind, 'other')


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def _detail(row):
    if row is None:
        return None
    raw = _encoded(row)
    if len(raw) > 1024:
        return dict(sha256=sha256(raw).hexdigest(), summarized=True)
    return row


def _records(board):
    for (kind, key), row in board.pcb.items():
        yield ('pcb', kind, key), row
    for footprint, rows in board.footprints.items():
        for (kind, key), row in rows.items():
            yield ('footprint/' + footprint, kind, key), row


def _unique(pairs):
    # Repeated keys cannot safely be represented by a field-level diff.
    data = dict(pairs)
    require(len(data) == len(pairs), 'duplicate_fields')
    return data


def _verified(path, digest):
    raw = work.stable_read(path)
    require(sha256(raw).hexdigest() == digest, 'stale_project')
    return raw


def _log(raw):
    lines = raw.decode('utf-8-sig').splitlines(keepends=True)
    scope = None
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            rows.append((None, None, None))
            continue
        header, body = split_record(line, number)
        meta = json.loads(header, object_pairs_hook=_unique)
        data = json.loads(body, object_pairs_hook=_unique) if body else None
        if meta['type'] == 'DOCHEAD':
            scope = {'PCB': 'pcb', 'FOOTPRINT': 'footprint/' + data['uuid']}.get(data['docType'])
        rows.append(((scope, meta['type'], meta.get('id')), meta, data))
    return lines, rows


def _residual(lines, rows, changes):
    """Mask only last, matched bodies. Headers, history and skipped documents stay visible."""
    lines = lines.copy()
    indexes = {}
    for i, (key, _, _) in enumerate(rows):
        if key in changes:
            indexes[key] = i
    for index in indexes.values():
        header, body = lines[index].split('||', 1)
        json.loads(body.rstrip('\r\n').removesuffix('|'), object_pairs_hook=_unique)
        lines[index] = header + '||' + body[len(body.rstrip('\r\n').removesuffix('|')):]
    return lines


def _stamp(record):
    version, update = record.get('version'), record.get('updateTime')
    if type(update) is int and 10**12 <= update < 10**13 and version == str(update):
        return update
    return None


def _without(record, *keys):
    return {key: value for key, value in record.items() if key not in keys}


def _profile_save(base, new, old, current):
    raw = [_verified(Path(plan['root']) / plan['project'], digest)
           for plan, digest in ((base, old), (new, current))]
    a, b = [json.loads(data, object_pairs_hook=_unique) for data in raw]
    pa, pb = [doc['profile']['pcbs'][base['pcbId']] for doc in (a, b)]
    before, after = _stamp(pa), _stamp(pb)
    if before is None or after is None or before >= after:
        return None
    for entry in (pa, pb):
        del entry['version'], entry['updateTime']
    old_stamp = str(before).encode()
    new_stamp = str(after).encode()
    pattern = rb'("version":\s*")' + old_stamp + rb'(",\s*"updateTime":\s*)' + old_stamp + rb'(?=\s*[,}])'
    if _encoded(a) == _encoded(b) and any(
            raw[0][:m.start()] + m[1] + new_stamp + m[2] + new_stamp + raw[0][m.end():] == raw[1]
            for m in re.finditer(pattern, raw[0])):
        return before, after
    return None


def _pcb_save(rows, stamps):
    key = ('pcb', 'DOCHEAD', None)
    heads = [[row for row in side if row[0] == key] for side in rows]
    if any(len(side) != 1 for side in heads):
        return False
    (_, left_header, a), (_, right_header, b) = [side[0] for side in heads]
    if _encoded(left_header) != _encoded(right_header) or (_stamp(a), _stamp(b)) != stamps:
        return False
    fields = ('client', 'version', 'updateTime')
    return (_encoded(_without(a, *fields)) == _encoded(_without(b, *fields))
            and all(isinstance(row.get('client'), str) and re.fullmatch('[0-9a-f]{16}', row['client'])
                    for row in (a, b)))


def _appended_lines(lines, rows, widths, new_records):
    """Recognize one complete, final width-only update per target in a suffix."""
    a, b = rows
    extra = len(b) - len(a)
    if not 0 < extra <= len(widths):
        return None
    seen = set()
    # Ticket counters may have separate ranges for embedded footprints.
    previous_ticket = max((meta.get('ticket', 0) for key, meta, _ in a
                           if key and key[0] == 'pcb' and type(meta.get('ticket')) is int), default=0)
    for key, meta, body in b[len(a):]:
        if (key not in widths or key in seen or meta.keys() != {'type', 'ticket', 'id'}
                or type(meta['ticket']) is not int or meta['ticket'] <= previous_ticket
                or _encoded(body) != _encoded(new_records[key])):
            return None
        seen.add(key)
        previous_ticket = meta['ticket']
    return lines[1][:len(a)], b[:len(a)], seen


def _pour_geometry(body):
    if type(body) is not dict or body.keys() != {'pourFill'}:
        return None
    fill = body['pourFill']
    if type(fill) is not list or not fill:
        return None
    ids = set()
    for shape in fill:
        if (type(shape) is not dict or shape.keys() != {'id', 'strokeWidth', 'fill', 'path'}
                or not isinstance(shape['id'], str) or not re.fullmatch('[0-9a-f]{16}', shape['id'])
                or shape['id'] in ids or type(shape['fill']) is not bool
                or type(shape['strokeWidth']) not in (int, float) or shape['strokeWidth'] < 0
                or type(shape['path']) is not list or not shape['path']
                or any(type(path) is not list or len(path) < 5
                       or any(type(value) not in (int, float) and value not in ('L', 'ARC')
                              for value in path) for path in shape['path'])):
            return None
        ids.add(shape['id'])
    return [_without(shape, 'id') for shape in fill]


def _pour_change(key, a, b):
    scope, kind, identifier = key
    if scope != 'pcb' or kind != 'POURED' or not isinstance(identifier, str):
        return None
    try:
        candidate = json.loads(identifier)
    except json.JSONDecodeError:
        return None
    if (type(candidate) is not list or len(candidate) != 2 or candidate[0] != 'POURED'
            or not isinstance(candidate[1], str)):
        return None
    source = candidate[1]
    source_key = 'pcb', 'POUR', source
    if source_key not in a or _encoded(a[source_key]) != _encoded(b.get(source_key)):
        return None
    before, after = _pour_geometry(a.get(key)), _pour_geometry(b.get(key))
    if before is None or after is None:
        return None
    layer = a[source_key].get('layerId')
    if type(layer) is not int or layer not in (1, 2):
        return None
    return dict(sourceId=source, layer=layer, geometryChanged=_encoded(before) != _encoded(after),
                before=dict(sha256=sha256(_encoded(before)).hexdigest(), summarized=True),
                after=dict(sha256=sha256(_encoded(after)).hexdigest(), summarized=True))


def _compare_pcb(base, new, matched, widths, b):
    name = base['pcb']
    if name != new['pcb'] or base['files'][name] == new['files'][name]:
        return False, False, set(), False
    raw = [_verified(Path(plan['root']) / name, plan['files'][name]) for plan in (base, new)]
    if raw[0].startswith(b'\xef\xbb\xbf') != raw[1].startswith(b'\xef\xbb\xbf'):
        return False, False, set(), False
    (left, left_rows), (right, right_rows) = map(_log, raw)
    project = base['project']
    native = (bool(widths) and project == new['project']
              and base['files'][project] != new['files'][project])
    if native:
        stamps = _profile_save(base, new, base['files'][project], new['files'][project])
        native = bool(stamps) and _pcb_save((left_rows, right_rows), stamps)
    if not native:
        equal = bool(matched) and _residual(left, left_rows, matched) == _residual(right, right_rows, matched)
        return equal, False, set(), False

    head = ('pcb', 'DOCHEAD', None)
    masked = matched | {head}
    if _residual(left, left_rows, masked) == _residual(right, right_rows, masked):
        return True, True, set(), False
    if (left_rows[-1][0] in matched and left_rows[-1][0] == right_rows[-1][0]
            and left[-1].endswith('|\n') and right[-1].endswith('}')
            and right_rows[-1][2] is not None):
        compact = left[:-1] + [left[-1][:-2]]
        if _residual(compact, left_rows, masked) == _residual(right, right_rows, masked):
            return True, True, set(), True
    appended = _appended_lines((left, right), (left_rows, right_rows), widths, b)
    if appended:
        prefix, rows, updated = appended
        if not left[-1].endswith(('\r', '\n')):
            prefix[-1] = prefix[-1].rstrip('\r\n')
        masked -= updated
        if _residual(left, left_rows, masked) == _residual(prefix, rows, masked):
            return True, True, updated, False
    return False, True, set(), False


def _bom(root):
    path = root / 'BOM.csv'
    if not path.exists():
        return None
    require(path.stat().st_size <= 16 * 1024**2, 'oversize_bom')
    return sha256(work.stable_read(path)).hexdigest()


def _diff(before, after, bills):
    base, _, left = before
    new, _, right = after
    ids = ('boardId', 'pcbId', 'schematicId', 'sheetId')
    require(all(base[k] == new[k] for k in ids), 'different_board')
    a, b = dict(_records(left)), dict(_records(right))
    groups = {name: dict(status='unchanged', count=0) for name in GROUPS}
    changes, uncertain, effects = [], set(), []
    differing = {key for key in a.keys() | b.keys() if _encoded(a.get(key)) != _encoded(b.get(key))}
    matched = differing & a.keys() & b.keys()
    widths = {key for key in matched if key[:2] == ('pcb', 'LINE') and
              _encoded(_without(a[key], 'width')) == _encoded(_without(b[key], 'width'))}
    residual_matched = {key for key in matched if key[1] != 'DOCHEAD'}
    pcb_equal, native, appended, terminal = _compare_pcb(base, new, residual_matched, widths, b)
    total = 0

    def add(group, row, status='changed'):
        nonlocal total
        total += 1
        groups[group]['count'] += 1
        if groups[group]['status'] != 'unmatched':
            groups[group]['status'] = status
        if len(changes) < LIMIT:
            changes.append(dict(group=group, **row))

    for key in sorted(differing, key=str):
        old, current = a.get(key), b.get(key)
        scope, kind, identifier = key
        if native and key == ('pcb', 'DOCHEAD', None):
            fields = [field for field in ('client', 'updateTime', 'version') if old[field] != current[field]]
            effects.append(dict(path=base['pcb'], kind='DOCHEAD', fields=fields,
                                before={field: old[field] for field in fields},
                                after={field: current[field] for field in fields}))
            continue
        if native and (pour := _pour_change(key, a, b)):
            effects.append(dict(path=base['pcb'], kind='POURED', id=identifier,
                                sourceId=pour['sourceId'], field='pourFill.id',
                                beforeSha256=sha256(_encoded(old)).hexdigest(),
                                afterSha256=sha256(_encoded(current)).hexdigest(),
                                geometryChanged=pour['geometryChanged']))
            if pour['geometryChanged']:
                add('copper', dict(document=scope, kind=kind, id=identifier, fields=['pourFill'], **pour))
            continue
        group = 'footprints' if scope != 'pcb' else _group(kind, current or old)
        status = 'changed'
        if old is None or current is None:
            status = 'unmatched'
            uncertain.update((base['pcb'], new['pcb']))
        if group == 'other':
            uncertain.update((base['pcb'], new['pcb']))
        previous, latest = old or {}, current or {}
        fields = sorted(k for k in previous.keys() | latest.keys()
                        if k not in previous or k not in latest or _encoded(old[k]) != _encoded(current[k]))
        item = dict(document=scope, kind=kind, id=identifier, fields=fields,
                    before=_detail(old), after=_detail(current))
        if kind == 'LINE' and scope == 'pcb' and status == 'changed':
            item.update(net=current['netName'], layer=current['layerId'],
                        beforeMil=old['width'], afterMil=current['width'])
        add(group, item, status)
    if appended:
        effects.append(dict(path=base['pcb'], kind='width_history', ids=sorted(key[2] for key in appended)))
    if terminal:
        effects.append(dict(path=base['pcb'], kind='final_record_terminator'))

    files = []
    for name in sorted(base['files'].keys() | new['files'].keys()):
        old, current = base['files'].get(name), new['files'].get(name)
        if old == current:
            continue
        row = dict(path=name, beforeSha256=old, afterSha256=current)
        files.append(row)
        if name == base['pcb'] == new['pcb']:
            if not pcb_equal:
                uncertain.add(name)
        elif native and name == base['project'] == new['project']:
            effects.append(dict(path=name, kind='pcb_profile', pcbId=base['pcbId'],
                                fields=['updateTime', 'version']))
        else:
            uncertain.add(name)
            add('schematic' if name.lower().endswith(('.esch2', '.ecfg')) else 'other', row, 'file_only')
    if bills[0] != bills[1]:
        row = dict(path='BOM.csv', beforeSha256=bills[0], afterSha256=bills[1])
        files.append(row)
        add('bom', row, 'file_only')
        uncertain.add('BOM.csv')
    elif bills[0] is None and not groups['bom']['count']:
        groups['bom']['status'] = 'not_covered'
    return dict(status='available', scope='saved_records', baseProjectSha256=base['projectSha256'],
                projectSha256=new['projectSha256'], basePcbSha256=left.digest, pcbSha256=right.digest,
                baseBomSha256=bills[0], bomSha256=bills[1], groups=groups, changes=changes,
                count=total, truncated=total > LIMIT, changedFiles=files, unresolvedFiles=sorted(uncertain),
                saveEffects=effects,
                pauseHandoff=True, **POLICY)


def compare_copy(bound, baseline):
    """Compare without switching the user's binding, including on stale reads."""
    failure = dict(pauseHandoff=True, **POLICY)
    if issue := bound.issue():
        return dict(issue, **failure)
    try:
        rel = Path(baseline)
        require(baseline and not rel.anchor and ':' not in baseline and '..' not in rel.parts,
                'workspace_relative_only')
        folder = work.checked_path(bound.root / rel)
        require(folder.is_relative_to(bound.root), 'outside_workspace')
        project = work.project_in_folder(folder)
        require(project != bound.project, 'same_project')
        roots = (folder, bound.project.parent)
        bills = tuple(map(_bom, roots))
        before = work.observation_snapshot(project)
        after = work.observation_snapshot(bound.project)
        require(after[0]['files'] == bound.plan['files'], 'stale_project')
        result = _diff(before, after, bills)
        require(work.snapshot(folder) == before[0]['files'] and tuple(map(_bom, roots)) == bills,
                'stale_project')
        if issue := bound.issue():
            return dict(issue, **failure)
        return canonical_zeros(result)
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError, RuntimeError) as error:
        if issue := bound.issue():
            return dict(issue, **failure)
        reason = str(error) if type(error) is ValueError else 'invalid_project'
        stale = reason == 'stale_project' or '变化' in reason or '保存，' in reason or '已改变' in reason
        return dict(status='stale' if stale else 'unavailable', reason=reason[:200], **failure)
