"""Offline checks for the full-catalog comparison."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_path_catalog as study
from check_path_ab import encode
from check_path_choice import request
from path_choice_tools import PATH


def specs():
    return [SimpleNamespace(name=name, description='current ' + name,
                            annotations=SimpleNamespace(readOnlyHint=True),
                            inputSchema=dict(type='object', properties={}), outputSchema=None)
            for name in study.FIELDS]


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    def test_original_catalog_excludes_later_endpoint_comparisons(self):
        row = dict(status='unknown', reason='no_supported_chain', steps=[])
        ctx = dict(pathEvidence=[dict(row, endpointComparison={'status': 'unique'})])
        self.assertEqual(study.project_result(PATH, ctx), dict(pathEvidence=[row]))
        self.assertIn('endpointComparison', ctx['pathEvidence'][0])

    def test_paired_catalog(self):
        rows = study.cases()
        catalogs = study.catalog(specs())
        plan = study.manifest(rows, catalogs, {})
        self.assertEqual(len(plan['trials']), 20)
        self.assertEqual(sum(len(row['pairs']) for row in rows.values()), 16)
        self.assertEqual(sum(row['first'] == 'new' for row in rows.values()), 5)
        for row in rows.values():
            self.assertNotIn('banyu_', row['prompt'] + row['question'] + row['review'])
            messages = [dict(role='system', content=row['prompt']), dict(role='user', content=row['question'])]
            a, b = [deepcopy(request(messages, tools, True)) for tools in catalogs.values()]
            self.assertEqual([t['function']['name'] for t in a['tools']], list(study.FIELDS))
            old, new = [next(t['function'] for t in body['tools'] if t['function']['name'] == PATH)
                        for body in (a, b)]
            self.assertNotEqual(old.pop('description'), new.pop('description'))
            self.assertEqual(encode(a), encode(b))

    def test_incomplete_or_changed_catalog(self):
        for bad in (specs()[1:], specs() + specs()[:1]):
            with self.assertRaises(ValueError):
                study.catalog(bad)
        tools = specs()
        tools[1].annotations.readOnlyHint = False
        with self.assertRaises(ValueError):
            study.catalog(tools)

    def test_example_pairing_and_neutrality(self):
        rows = {k: v for k, v in study.cases().items() if v['pairs']}
        plan = study.recovery_plan(rows, study.catalog(specs()), {}, example=True)
        self.assertEqual(len(plan['trials']), 8)
        self.assertEqual(plan['tools']['specific'], plan['tools']['example'])
        self.assertEqual([v['arm'] for v in plan['trials'].values()],
                         ['specific', 'example', 'example', 'specific'] * 2)
        for row in rows.values():
            for pair in row['pairs']:
                for endpoint in pair.values():
                    self.assertNotIn(endpoint, study.EXAMPLE_HINT)

    async def test_recovery_changes_only_diagnostic(self):
        row = study.cases()['weave']
        catalogs = study.catalog(specs())
        plan = study.recovery_plan({'weave': row}, catalogs, {})
        self.assertEqual(list(plan['trials']), ['weave-generic', 'weave-specific'])
        prefixes = []
        for arm, hint in [('generic', study.GENERIC), ('specific', study.PAIR_HINT)]:
            self.assertEqual(plan['tools'][arm], catalogs['new'])
            invoke = AsyncMock(return_value=dict(error=hint))
            messages = []
            await study.seed_error(messages, plan, arm, invoke)
            invoke.assert_awaited_once_with(dict(name=PATH, arguments='{"paths_only": true}'))
            self.assertEqual(messages[-1].pop('content'), encode(dict(error=hint)))
            prefixes.append(messages)
        self.assertEqual(*prefixes)
        with self.assertRaisesRegex(ValueError, 'opening diagnostic'):
            await study.seed_error([], plan, 'generic', invoke)

    def test_exact_needs_request_and_return(self):
        row = study.cases()['fan']
        pairs = row['pairs']
        fn = dict(name=PATH, arguments=encode(dict(path_pairs=pairs)))
        brief = dict(pathSummary=dict(paths=pairs))
        detail = dict(pathEvidence=[{k: dict(selector=v) for k, v in p.items()} for p in pairs])
        for out in (brief, detail):
            result = study.grade(row, encode(row['gold']), [(fn, out)])
            self.assertTrue(result['firstExact'])
            self.assertEqual(result['correct'], 4)
        for out in (dict(objects=[]), dict(error='invalid'), dict(pathSummary=dict(paths=pairs[::-1]))):
            self.assertFalse(study.grade(row, '[]', [(fn, out)])['exact'])
        fn['arguments'] = encode(dict(path_pairs=pairs[:1]))
        self.assertFalse(study.grade(row, '[]', [(fn, brief)])['exact'])

    def test_path_misuse_is_separate_from_answer(self):
        row = study.cases()['positions']
        for args, attempted in ((dict(kind='pad'), False), (dict(include_review=True), False),
                                (dict(paths_only=True), True), (dict(path_pairs=[{}]), True),
                                (dict(path_pairs=[]), True), (dict(path_pairs=None), False)):
            fn = dict(name=PATH, arguments=encode(args))
            result = study.grade(row, encode(row['gold']), [(fn, dict(error='invalid'))])
            self.assertEqual(result['attempted'], attempted)
            self.assertFalse(result['exact'])
            self.assertEqual(result['correct'], 1)

    def test_no_partial_or_coerced_scores(self):
        match = study.matched
        self.assertFalse(match(dict(a=True), dict(a=1)))
        self.assertFalse(match(dict(a=1, extra=2), dict(a=1)))
        self.assertFalse(match([1, 2], [2, 1]))
        self.assertFalse(match(7, .1778))
        self.assertTrue(match(.1778001, .1778))
        self.assertFalse(study.grade(study.cases()['pins'], 'invalid', [])['correct'])

    async def test_bound_project_only(self):
        tools = specs()
        client = AsyncMock()
        for spec in tools:
            if spec.name == 'banyu_open_project':
                spec.inputSchema = dict(type='object', properties=dict(project=dict(type='string')), required=['project'])
        invoke = study.adapter(client, tools, {})
        for name, args in (('banyu_open_project', dict(project='../other')), ('banyu_read_reference', {}),
                           ('other', {}), ('banyu_net', dict(unexpected=1))):
            self.assertIn('error', await invoke(dict(name=name, arguments=encode(args))))
        client.call_tool.assert_not_awaited()

    async def test_feedback_only_for_known_missing_pair_error(self):
        tools = specs()
        spec = next(s for s in tools if s.name == PATH)
        spec.inputSchema['properties'] = dict(paths_only=dict(type='boolean'), path_pairs=dict(type='array'))
        client = AsyncMock()
        ctx = dict(status='unavailable', applied=False, errorType='ValueError', message=study.PAIR_HINT)
        client.call_tool.return_value = SimpleNamespace(isError=False, structuredContent=ctx)
        missing = dict(name=PATH, arguments=encode(dict(paths_only=True)))
        generic = dict(error='invalid PCB query or incompatible filters')
        self.assertEqual(await study.adapter(client, tools, {})(missing), generic)
        invoke = study.adapter(client, tools, {}, feedback=True)
        self.assertEqual(await invoke(missing), dict(error=study.PAIR_HINT))
        example = study.adapter(client, tools, {}, feedback=True, example=True)
        self.assertEqual(await example(missing), dict(error=study.EXAMPLE_HINT))
        for args in ({}, dict(paths_only=True, path_pairs=study.cases()['weave']['pairs'])):
            self.assertEqual(await invoke(dict(name=PATH, arguments=encode(args))), generic)
        for change in (dict(errorType='OSError'), dict(message=study.PAIR_HINT + ' local/project'),
                       dict(status='blocked'), dict(applied=True)):
            client.call_tool.return_value.structuredContent = dict(ctx, **change)
            self.assertEqual(await invoke(missing), generic)
            self.assertEqual(await example(missing), generic)

    def test_local_paths_and_time_omitted(self):
        self.assertEqual(study.project_result('banyu_list_projects', dict(boundProject='local')), {})
        ctx = dict(status='available', project='local', message='local', savedReport=dict(path='local'),
                   reviewFacts=dict(observedAt='varies', scope='whole_board', nets=[], total=0, offset=0, nextOffset=None))
        result = study.project_result(PATH, ctx)
        self.assertNotIn('local', encode(result))
        self.assertNotIn('varies', encode(result))
        self.assertEqual(result['reviewFacts']['scope'], 'whole_board')
