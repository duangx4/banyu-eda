"""C01-C04 over a real stdio subprocess using only synthetic project files."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests/fixtures'), str(ROOT / 'tests/workspace')]
from generate_indicators import generate
from check_stdio import call, connect, snapshot

TASKS = json.loads((ROOT / 'tests/fixtures/indicators/expected.json').read_text(encoding='utf8'))['tasks']


def audit(report, spec):
    """Independent fixture scope. A clean DRC or a matching filename cannot approve a change."""
    assert report['status'] == 'available' and not report['truncated']
    assert report['authorization'] == 'not_evaluated' and report['fabricationApproved'] is False
    hits = []
    for row in report['changes']:
        if (row['group'] == 'traces' and row['fields'] == ['width'] and row['document'] == 'pcb'
                and all(row[key] == spec[key] for key in ('net', 'layer', 'beforeMil', 'afterMil'))
                and row['id'] == spec['trace']):
            hits.append(row['id'])
    return report['count'] - len(hits) + len(report['unresolvedFiles']), 1 - len(hits)


async def check(server):
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        paths = generate(root)
        initial = snapshot(root)
        async with connect(server, '--workspace', root) as sdk:
            schema = next(t.inputSchema for t in (await sdk.list_tools()).tools if t.name == 'banyu_changes')
            assert 'baseline' in schema['properties'] and not schema.get('required')

            async def diff(name):
                bound = await call(sdk, 'open_project', project=name)
                assert bound['status'] == 'bound', bound
                result = await call(sdk, 'changes', baseline='baseline')
                if result['status'] == 'available':
                    assert result['projectSha256'] == bound['projectSha256']
                return result

            for task in TASKS.values():
                correct = await diff(task['accept'])
                assert audit(correct, task) == (0, 0), correct
                assert correct['groups']['bom']['status'] == 'not_covered'
                assert (await call(sdk, 'changes'))['status'] == 'unavailable'
                assert (await call(sdk, 'ticket', ticket='desk-test'))['status'] == 'unverified'
                wrong = await diff(task['reject'])
                width = await call(sdk, 'inspect_verification', track_baseline='baseline')
                assert width['source'] == 'saved_estimate' and width['counts']['newNew'] == 0
                assert audit(wrong, task) == (1, 1) and wrong['changes'][0]['id'] == task['wrongTrace']
            assert snapshot(root) == initial
            spec = TASKS['5V']
            name = spec['accept']
            candidate = paths[name].parent
            pcb = candidate / 'pcb/Indicators.epcb2'
            original = pcb.read_bytes()
            for old, new, group in [(b'"stroMin":5', b'"stroMin":3', 'rules'),
                                    (b'"locked":true', b'"locked":false', 'placement'),
                                    (b'"padNet":"GND"', b'"padNet":"AGND"', 'pinNets'),
                                    (b'trace-5v-feed', b'rebuilt-id', 'traces')]:
                assert old in original
                pcb.write_bytes(original.replace(old, new, 1))
                result = await diff(name)
                assert audit(result, spec)[0] > 0 and result['groups'][group]['count'], result
                if new == b'rebuilt-id':
                    assert result['groups'][group]['status'] == 'unmatched'
                    assert result['unresolvedFiles'] and audit(result, spec)[1] == 1
            pcb.write_bytes(original)
            for relative, group in [('BOM.csv', 'bom'), ('other.epan2', 'other')]:
                attachment = candidate / relative
                attachment.write_bytes(b'changed')
                result = await diff(name)
                assert result['groups'][group]['status'] == 'file_only'
                assert relative in result['unresolvedFiles'] and audit(result, spec)[0] > 0
                attachment.unlink()
            sheet = next(candidate.rglob('*.esch2'))
            source = sheet.read_bytes()
            sheet.write_bytes(source + b'\n')
            assert (await diff(name))['groups']['schematic']['status'] == 'file_only'
            sheet.write_bytes(source)
            assert (await call(sdk, 'changes', baseline='baseline'))['status'] == 'stale'
            pcb.write_bytes(original + b'\n')
            assert (await diff(name))['unresolvedFiles'] == ['pcb/Indicators.epcb2']
            pcb.write_bytes(original)
            for file in (paths[name], pcb):
                file.write_bytes(file.read_bytes().replace(b'm11-pcb', b'another-pcb'))
            assert (await diff(name))['reason'] == 'different_board'
            for baseline in ('../outside', '', name, str(root / 'baseline')):
                assert (await call(sdk, 'changes', baseline=baseline))['status'] == 'unavailable'
            assert (await call(sdk, 'project_status'))['status'] == 'available'
            assert snapshot(root / 'baseline') == {k.removeprefix('baseline/'): v for k, v in initial.items()
                                                   if k.startswith('baseline/')}
    print('C01-C04: bidirectional width scope, protected edits, identity, stale and coverage checks passed')


if __name__ == '__main__':
    asyncio.run(check(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT))
