"""Read-only comparison of two independently inventoried saved projects."""
from hashlib import sha256
import json
from pathlib import Path

from ..core.values import canonical_zeros, require
from ..workspace import project as work

GROUPS = ('components', 'placement', 'footprints', 'pinNets', 'outline', 'holes',
          'traces', 'vias', 'rules', 'schematic', 'bom', 'other')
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


def _residual(path, digest, changes):
    """Mask only last, matched bodies. Headers, history and skipped documents stay visible."""
    raw = work.stable_read(path)
    require(sha256(raw).hexdigest() == digest, 'stale_project')
    lines = raw.decode('utf-8-sig').splitlines(keepends=True)
    scope, indexes = None, {}
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        header, body = line.rstrip('\r\n').removesuffix('|').split('||', 1)
        meta = json.loads(header, object_pairs_hook=_unique)
        if meta['type'] == 'DOCHEAD':
            doc = json.loads(body, object_pairs_hook=_unique)
            scope = {'PCB': 'pcb', 'FOOTPRINT': 'footprint/' + doc['uuid']}.get(doc['docType'])
        key = (scope, meta['type'], meta.get('id'))
        if key in changes:
            indexes[key] = i
    for index in indexes.values():
        header, body = lines[index].split('||', 1)
        json.loads(body.rstrip('\r\n').removesuffix('|'), object_pairs_hook=_unique)
        lines[index] = header + '||' + body[len(body.rstrip('\r\n').removesuffix('|')):]
    return raw.startswith(b'\xef\xbb\xbf'), sha256(''.join(lines).encode()).digest()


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
    changes, matched, uncertain = [], set(), set()
    total = 0

    def add(group, row, status='changed'):
        nonlocal total
        total += 1
        groups[group]['count'] += 1
        if groups[group]['status'] != 'unmatched':
            groups[group]['status'] = status
        if len(changes) < LIMIT:
            changes.append(dict(group=group, **row))

    for key in sorted(a.keys() | b.keys(), key=str):
        old, current = a.get(key), b.get(key)
        if _encoded(old) == _encoded(current):
            continue
        scope, kind, identifier = key
        group = 'footprints' if scope != 'pcb' else _group(kind, current or old)
        status = 'changed'
        if old is None or current is None:
            status = 'unmatched'
            uncertain.update((base['pcb'], new['pcb']))
        else:
            matched.add(key)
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

    files = []
    for name in sorted(base['files'].keys() | new['files'].keys()):
        old, current = base['files'].get(name), new['files'].get(name)
        if old == current:
            continue
        row = dict(path=name, beforeSha256=old, afterSha256=current)
        files.append(row)
        if name == base['pcb'] == new['pcb']:
            if (not matched or _residual(Path(base['root']) / name, old, matched) !=
                    _residual(Path(new['root']) / name, current, matched)):
                uncertain.add(name)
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
