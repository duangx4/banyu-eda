"""Exercise an isolated pre-M11 session without creating a native checkout."""
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/fixtures'))
sys.path.insert(0, str(ROOT / 'tests/workspace'))
from generate_indicators import write_project
from check_stdio import append_empty_line, call, connect, snapshot


async def check(server):
    runs = server / 'native-replay'
    folder = runs / 'desk-work-test0001'
    project = write_project(folder / 'edit/Indicators', None)
    pcb = 'pcb/Indicators.epcb2'
    (folder / 'original.epcb2').write_bytes((project.parent / pcb).read_bytes())
    record = dict(project=project.name, pcb=pcb, pcbId='m11-pcb', sheetId='m11-sheet',
                  files=snapshot(project.parent))
    (folder / 'session.json').write_text(json.dumps(record), encoding='utf8')
    before = snapshot(folder)
    async with connect(server, '--workspace', runs) as sdk:
        bound = await call(sdk, 'open_project', project=str(project))
        assert bound['status'] == 'bound', bound
        changes = await call(sdk, 'changes')
        assert changes['changedNets']['count'] == changes['changedParts']['count'] == 0
        assert not changes['fabricationApproved']
        assert snapshot(folder) == before
        append_empty_line(next(project.parent.rglob('*.esch2')))
        after = snapshot(folder)
        for name, args in [('changes', {}), ('ticket', {'ticket': 'desk-test'})]:
            reply = await call(sdk, name, **args)
            assert reply['status'] == 'stale' and reply['pauseHandoff'], reply
            assert reply['fabricationApproved'] is False
        assert snapshot(folder) == after
    print('Legacy saved changes and ticket invalidation passed')


if __name__ == '__main__':
    asyncio.run(check(Path(sys.argv[1]).resolve()))
