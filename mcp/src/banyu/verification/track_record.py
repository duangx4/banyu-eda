"""Verify an optional CLI record against the calculated per-layer violations."""
from .track_rules import CELLS, check, number


def validate_record(report,result):
    """Records are user-supplied evidence, never an authenticated attestation."""
    check(report['format']=='banyu.track/1' and report['cli']=='4.1.128.eafc08c8', 'record_format')
    for k in ('oldProject','newProject','oldPcb','newPcb'):
        check(report[k] == result[k], 'stale_report')
    check(set(report['cells']) == set(CELLS), 'incomplete_matrix')
    for name in CELLS:
        cell = report['cells'][name]
        policy = result['reference' if name.endswith('Old') else 'candidate']
        expected = [dict(id=r['id'],layer=r['layer'],widthMil=r['beforeMil' if name.startswith('old') else 'afterMil'])
                    for r in result['rows'] if name in r['fails']]
        check(type(cell['total']) is int and cell['total']==len(expected)
              and type(cell['failedItems']) is int and cell['failedItems']==0
              and number(cell['minMil']) and isinstance(cell['errors'],list)
              and all(type(e['layer']) is int and number(e['widthMil']) for e in cell['errors'])
              and cell['minMil']==policy['minMil'] and cell['name']==policy['name']
              and cell['errors']==expected and type(cell['groups']) is int and cell['groups']==8, 'record_mismatch')
