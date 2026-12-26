"""Offline checks for model permissions, neutral pairing, replay and scoring."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_path_choice as runner
from check_path_ab import digest, encode, save
from path_choice_cases import exercise
from path_choice_tools import PATH, available, calculate, dispatch


class ChoiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.task, self.gold = exercise('fork', 7.5)
        self.query = AsyncMock(return_value=dict(paths=[]))

    def test_pairing(self):
        for mode in (False, True):
            plan = runner.plan({}, mode)
            self.assertEqual(len(plan['trials']), 8)
            self.assertEqual(available('base', mode), available('plus', mode)[:-1])
            self.assertEqual(available('plus', mode)[-1]['function']['name'], PATH)
            arms = []
            for a, b in zip(plan['order'][::2], plan['order'][1::2], strict=True):
                left, right = (plan['trials'][k].copy() for k in (a, b))
                arms.append(left.pop('arm'))
                self.assertNotEqual(arms[-1], right.pop('arm'))
                self.assertEqual(left, right)
            self.assertEqual(arms.count('base'), 2)
            self.assertNotIn('8 mil', plan['prompt'])
            self.assertNotIn(PATH, plan['prompt'])

    def test_order_probe(self):
        original = runner.plan({}, True)
        front = runner.plan({}, True, True)
        self.assertEqual(front['prompt'], original['prompt'])
        tools = original['tools']['plus']
        self.assertEqual(front['tools']['front'], tools[-1:] + tools[:-1])
        for key, item in front['trials'].items():
            self.assertEqual(dict(item, arm='plus'), original['trials'][key.replace('front', 'plus')])

    def test_explicit_control_separate(self):
        probe = runner.plan({}, True, control=True)
        main = runner.plan({}, True)
        self.assertEqual(probe['order'], ['bridge-10-plus'])
        self.assertIn(PATH, probe['prompt'])
        self.assertNotIn(PATH, main['prompt'])
        self.assertEqual(probe['tools']['plus'], main['tools']['plus'])
        self.assertEqual(probe['trials']['bridge-10-plus'], main['trials']['bridge-10-plus'])

    def test_thresholds(self):
        for name in ('fork', 'bridge'):
            low, high = (exercise(name, t)[1] for t in (7.5, 10))
            self.assertEqual(sum(item['decision'] == 'review' for item in low), 1)
            self.assertEqual(sum(a['decision'] != b['decision'] for a, b in zip(low, high)), 2)
            self.assertEqual([r['decision'] for r in high if r['width'] == 10], ['within'])
        self.assertEqual(self.gold[0]['decision'], 'within')

    async def test_capability_boundary(self):
        fn = dict(name=PATH, arguments=encode(dict(path_pairs=self.task['pairs'])))
        self.assertIn('error', await dispatch('base', fn, self.task, self.query))
        for args in ('{}', '{"path_pairs":[]}', '{"path_pairs":[],"path_pairs":[]}',
                     encode(dict(path_pairs=self.task['pairs'], project='x')),
                     encode(dict(path_pairs=self.task['pairs'] * 2))):
            self.assertIn('error', await dispatch('plus', dict(fn, arguments=args), self.task, self.query))
        self.query.assert_not_awaited()
        self.assertEqual(await dispatch('plus', fn, self.task, self.query), dict(paths=[]))
        self.query.assert_awaited_once_with(self.task['pairs'])

    async def test_read(self):
        fn = dict(name='read_board', arguments='{}')
        for arm in ('base', 'plus'):
            self.assertIn('error', await dispatch(arm, fn, self.task, self.query))
            self.assertEqual(await dispatch(arm, fn, self.task, self.query, True), dict(board=self.task['board']))

    def test_script(self):
        result = calculate('return [typeof require,typeof process,typeof fetch,board.lines.length,'
                           'pairs.length,thresholdMil]', self.task)
        self.assertEqual(result, dict(value=['undefined'] * 3 + [8, 5, 7.5]))
        for code in ('while(true){}', 'return "x".repeat(4097)', 'throw 1'):
            self.assertIn('error', calculate(code, self.task))

    def test_script_locals_and_legacy_audit(self):
        code = 'const pairs = [1, 2]; return pairs.length'
        self.assertIn('error', calculate(code, self.task, legacy=True))
        self.assertEqual(calculate(code, self.task), dict(value=2))

    async def test_budget_and_replay(self):
        fn = dict(name=PATH, arguments=encode(dict(path_pairs=self.task['pairs'])))
        calls = [dict(id=str(i), type='function', function=fn) for i in range(runner.CALLS + 1)]
        wrong = deepcopy(self.gold)
        wrong[0]['decision'] = 'flag'
        answers = iter([dict(role='assistant', content='', tool_calls=calls),
                        dict(role='assistant', content=encode(wrong))])

        def simulate(client, session, body):
            msg = next(answers)
            self.assertEqual('tools' in body, 'tool_calls' in msg)
            return dict(message=msg, model=runner.MODEL, request=digest(body), finish='stop',
                        elapsed=1, tokens=dict.fromkeys(runner.TOKEN_KEYS, 1))

        with TemporaryDirectory() as tmp, patch.object(runner, 'fetch', simulate):
            async def run(client=None):
                return await runner.stage(Path(tmp), 'trial', [], self.task, self.gold, 'plus',
                                          self.query, client, 'test')

            result = await run(True)
            self.assertEqual(self.query.await_count, runner.CALLS)
            self.assertEqual(result['calls'][-1]['error'], 'tool budget exhausted')
            self.assertEqual((result['geometry'], result['decisions'], result['correct']), (5, 4, 4))
            self.assertEqual(await run(), result)
            self.query.return_value = dict(paths=['modified'])
            with self.assertRaisesRegex(ValueError, 'tool replay'):
                await run()

    async def test_request_drift(self):
        with TemporaryDirectory() as tmp:
            save(Path(tmp) / 'trial-0.json', dict(model=runner.MODEL, request='changed'))
            with self.assertRaisesRegex(ValueError, 'request mismatch'):
                await runner.stage(Path(tmp), 'trial', [], self.task, self.gold, 'base', self.query, None, 'test')
