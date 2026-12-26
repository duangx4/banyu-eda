"""Synthetic delivery for the reader only. Never use this as native evidence."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests/fixtures')]
from generate_indicators import FOOTPRINTS, PARTS, write_project
from src.banyu.workspace.project import observation_inventory
from src.banyu.verification.manifest import build_manifest

GROUPS = ('Clearance Error', 'Clearance Error in the same footprint', 'Physical Error',
          'Differential Pair Error', 'Connection Error', 'Netlist Error',
          'Panel Interference', 'Creepage Error')
EXPECTED = json.loads((ROOT / 'tests/fixtures/indicators/expected.json').read_bytes())


def write(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    path.write_bytes((text + '\n').encode())


def delivery(folder, *, create=False, wrong=False):
    folder.mkdir(parents=True)
    task = EXPECTED['tasks']['5V']
    plan, _ = observation_inventory(write_project(folder / 'project', task['wrongTrace'] if wrong else task['trace']))
    source = None if create else observation_inventory(write_project(folder / 'original', None))[0]['projectSha256']
    common = dict(runId='synthetic-only', cliVersion='synthetic-no-eda', operation='create' if create else 'revise',
                  projectSha256=plan['projectSha256'], pcbSha256=plan['pcbSha256'], identity=EXPECTED['identity'])
    write(folder / 'README.md', 'Synthetic fixture, no EDA. Discard after test.')
    write(folder / 'reports/review.md', 'No live checks. Do not deliver.')
    expected, observed, components = {}, {}, {}
    bom = ['Designator,Quantity,Manufacturer,Manufacturer Part,Supplier Part,Footprint,Value']
    for ref, (footprint, (x, y), nets, value) in PARTS.items():
        mpn, code = 'fixture-' + ref, 'test-' + ref
        pins = {str(i): net for i, net in enumerate(nets, 1)}
        expected[ref] = dict(pins=pins, bom={'Manufacturer': 'fixture', 'Manufacturer Part': mpn,
                                            'Supplier Part': code, 'Footprint': footprint, 'Value': value})
        props = {'Manufacturer Part': mpn, 'Supplier Part': code, 'FootprintName': footprint, 'Designator': ref}
        components[ref] = dict(props=props, pinInfoMap={n: dict(net=net) for n, net in pins.items()})
        bom.append(f'{ref},1,fixture,{mpn},{code},{footprint},{value}')
        observed[ref] = dict(id='pcb-' + ref, x=x, y=y, a=0, footprint=footprint, code=code,
                             pads=[[i, nets[i-1], x+dx, y+dy] for i, (dx, dy) in enumerate(FOOTPRINTS[footprint], 1)])
    write(folder / 'reports/BOM.csv', '\n'.join(bom))
    before = dict(startX=80, startY=80, endX=180, endY=80, width=6, netName='5V_IN', layerId=1, locked=False)
    changes = [] if create else [dict(group='traces', document='pcb', kind='LINE', id='trace-5v-feed',
                                     fields=['width'], before=before, after=dict(before, width=10),
                                     net='5V_IN', layer=1, beforeMil=6, afterMil=10)]
    write(folder / 'spec.json', dict(request='Synthetic indicator' if create else 'Only 5V feed to 10 mil',
                                    confirmed=True, baseline=None if create else 'original',
                                    baseProjectSha256=source, parts=expected, allowed=changes))
    write(folder / 'changes.json', dict(projectSha256=plan['projectSha256'], baseProjectSha256=source,
                                       unresolvedFiles=[], changes=changes))
    for i, phase in enumerate(('first', 'reopen')):
        target = folder / 'checks' / phase
        stamp = 1800000000000 + i*1000
        sid = 'test-' + phase
        write(target / 'session.json', dict(**common, phase=phase, sessionId=sid, startedAt=stamp, closedAt=stamp+200,
                                          action='open_readback' if i else 'save_readback',
                                          outcome='completed', errors=[], skipped=[]))
        detailed = dict(checkedAt=stamp+100, state='passed', totalCount=0, failedItems=[], skippedItems=[],
                        violations=[], groups=[dict(name=name, count=0) for name in GROUPS])
        write(target / 'report.json', dict(phase=phase, sessionId=sid, runId=common['runId'],
                                          projectSha256=plan['projectSha256'], pcbSha256=plan['pcbSha256'],
                                          erc=[], errors=[], detailed=detailed, all=observed))
        for name in ('sch.json', 'pcb.json'):
            write(target / name, dict(components=components))
        write(target / 'BOM.csv', '\n'.join(bom))
    write(folder / 'manifest.json', build_manifest(folder))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    root = parser.parse_args().output.resolve()
    delivery(root / 'valid')
    delivery(root / 'wrong-branch', wrong=True)
    delivery(root / 'missing-reopen')
    (root / 'missing-reopen/checks/reopen/report.json').unlink()
