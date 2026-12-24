"""Unit tests for MCP repair validation and archived verification reports."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from typing import get_args

from shapely.geometry import box

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.boardkit.mcp_repairs import validate_repairs
from tools.boardkit.mcp_workspace import Intent, opening_prompt, overview
from tools.boardkit.mcp_route import plan_route, rules
from tools.boardkit.mcp_verification import (
    DRC_GROUPS,
    EVIDENCE,
    REPAIR_EVIDENCE,
    inspect_report,
    project_fingerprint,
    required_evidence,
    stamp_report_fingerprints,
)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_empty_offers_free_input_and_does_not_initialize(self):
        result = overview(self.root)
        self.assertEqual((result['workspaceState'], result['nextAction']), ('empty', 'ask_intent'))
        self.assertEqual([x['id'] for x in result['options']], ['new_design', 'discuss', 'import', 'references'])
        self.assertIn('直接描述', result['question'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_explicit_intent_suppresses_menu_and_only_requests_missing_input(self):
        for intent in get_args(Intent):
            if intent != 'unspecified':
                with self.subTest(intent=intent):
                    result = overview(self.root, intent)
                    self.assertFalse(result['options'])
                    self.assertNotEqual(result['nextAction'], 'ask_intent')
        for intent in ('discuss', 'new_design', 'other'):
            self.assertFalse(overview(self.root, intent)['question'])
        self.assertEqual(overview(self.root, 'modify')['nextAction'], 'provide_project')
        self.assertEqual(overview(self.root, 'references')['nextAction'], 'provide_references')

    def test_references_are_metadata_only_and_internal_notes_are_ignored(self):
        (self.root/'.banyu').mkdir()
        (self.root/'.banyu'/'README.md').touch()
        (self.root/'desktop.ini').touch()
        self.assertEqual(overview(self.root)['workspaceState'], 'empty')
        for name in ['private.PDF', '图.JPG', '数据.csv', '图二.png']:
            (self.root/name).touch()
        with patch.object(Path, 'open', side_effect=AssertionError('must not open files')):
            result = overview(self.root)
        self.assertEqual(result['workspaceState'], 'references')
        self.assertEqual(result['referenceCounts'], dict(pdf=1, image=2, table=1))
        self.assertNotIn('private.PDF', str(result))
        self.assertEqual(result['options'][0]['id'], 'references')
        self.assertEqual(overview(self.root, 'references')['nextAction'], 'discuss_requirements')

    def test_nonproject_files_and_partial_projects_are_not_empty(self):
        (self.root/'data.bin').touch()
        self.assertEqual(overview(self.root)['workspaceState'], 'other')
        for ext in ('.eprj', '.eprj2', '.epro', '.epcb2', '.esch2'):
            with self.subTest(ext=ext):
                path = self.root/('Board' + ext)
                path.touch()
                self.assertEqual(overview(self.root)['workspaceState'], 'project_files')
                self.assertEqual(overview(self.root, 'check')['nextAction'], 'provide_project')
                path.unlink()

    def test_scan_error_is_never_an_empty_workspace(self):
        info = overview(self.root/'gone')
        self.assertGreater(info['scanErrors'], 0)
        self.assertEqual((info['workspaceState'], info['nextAction']), ('partial', 'retry_scan'))
        self.assertFalse(info['options'])

    def test_lone_project_lists_missing_files_without_reading_it(self):
        project = self.root/'incomplete.eprj3'
        project.touch()
        info = overview(self.root, 'modify')
        self.assertEqual((info['workspaceState'], info['nextAction']), ('incomplete', 'provide_project'))
        self.assertEqual(info['projects'][0]['missingFiles'], ['pcb/*.epcb2', '*.esch2'])
        (self.root/'pcb').mkdir()
        (self.root/'pcb'/'board.epcb2').touch()
        self.assertEqual(overview(self.root)['projects'][0]['missingFiles'], ['*.esch2'])

    def add_companions(self):
        (self.root/'pcb').mkdir()
        (self.root/'pcb'/'board.epcb2').touch()
        (self.root/'board.esch2').touch()

    def test_prompt_never_includes_paths_or_project_names(self):
        self.add_companions()
        (self.root/'private-name.EPRJ3').touch()
        info = overview(self.root)
        self.assertEqual(info['workspaceState'], 'single')
        prompt = opening_prompt(info)
        self.assertNotIn('private-name', prompt)
        self.assertNotIn(str(self.root), prompt)
        self.assertIn('检查设计问题', prompt)

    def test_multiple_candidates_and_lost_binding_never_auto_select_another_project(self):
        self.add_companions()
        a, b = self.root/'a.eprj3', self.root/'B.eprj3'
        b.touch()
        a.touch()
        info = overview(self.root, 'modify')
        self.assertEqual([p['relativePath'] for p in info['projects']], [a.name, b.name])
        self.assertEqual(info['nextAction'], 'choose_project')
        self.assertFalse(info['options'])
        self.assertEqual(overview(self.root, 'modify', b)['nextAction'], 'check_binding')
        self.assertEqual(overview(self.root, 'new_design')['nextAction'], 'discuss_requirements')
        b.unlink()
        self.assertEqual(overview(self.root, 'modify', b)['nextAction'], 'choose_project')
        self.assertEqual(overview(self.root, 'modify')['nextAction'], 'open_project')


class RepairValidationTests(unittest.TestCase):
    def setUp(self):
        self.edge = box(0, 0, 10, 8)
        self.nets = {'GND', 'VCC'}

    def line(self, **changes):
        row = ['GND', 1, 2.0, 2.0, 4.0, 2.0, .2]
        for index, value in changes.items():
            row[int(index)] = value
        return {'lines': [row]}

    def test_normalizes_valid_line_and_via_payload(self):
        result = validate_repairs({
            'lines': [['GND', 2, 2, 2, 4, 2, .2]],
            'vias': [['VCC', 6, 6]],
            'drill': .3,
            'via': .6,
        }, self.nets, self.edge)
        self.assertEqual(result['lines'], [['GND', 2, 2, 2, 4, 2, .2]])
        self.assertEqual(result['vias'], [['VCC', 6, 6]])

    def test_rejects_unsupported_fields_bad_net_and_bad_layer(self):
        for payload in (
            {'lines': [['GND', 12, 2, 2, 4, 2, .2]]},
            {'lines': [['NO_NET', 1, 2, 2, 4, 2, .2]]},
            {'lines': [['GND', 1, 2, 2, 4, 2, .2]], 'extra': True},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_repairs(payload, self.nets, self.edge)

    def test_rejects_non_finite_boolean_and_unrepresentably_large_numbers(self):
        for value in (float('nan'), float('inf'), 10 ** 500, True):
            payload = {'lines': [['GND', 1, 2, value, 4, 2, .2]]}
            with self.subTest(value=repr(value)), self.assertRaises(ValueError):
                validate_repairs(payload, self.nets, self.edge)

    def test_rejects_invalid_line_size_and_board_edge_crossing(self):
        for payload in (
            {'lines': [['GND', 1, 2, 2, 2, 2, .2]]},
            {'lines': [['GND', 1, 2, 2, 2.02, 2, .01]]},
            {'lines': [['GND', 1, .05, 2, 4, 2, .2]]},
            {'lines': [['GND', 1, 2, 2, 1001, 2, .2]]},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_repairs(payload, self.nets, self.edge)

    def test_rejects_outside_via_bad_drill_and_count_limits(self):
        cases = (
            {'vias': [['GND', .2, 3]]},
            {'vias': [['GND', 1001, 3]]},
            {'vias': [['GND', 3, 3]], 'drill': .6, 'via': .6},
            {'vias': [['GND', 3, 3]], 'drill': .3, 'via': 2.6},
            {'lines': [['GND', 1, 2, 2, 4, 2, .2]] * 25},
            {'lines': []},
        )
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_repairs(payload, self.nets, self.edge)

    def test_rejects_invalid_board_edge(self):
        with self.assertRaises(ValueError):
            validate_repairs(self.line(), self.nets, None)

    class ReplacementBoard:
        edge = box(0, 0, 20, 12)

        def __init__(self):
            self.pcb = {
                ('LINE', 'target'): {
                    'netName': 'CTRL', 'layerId': 1, 'startX': 118.110236,
                    'startY': -393.700787, 'endX': 236.220472, 'endY': -393.700787,
                    'width': 10.629921, 'locked': False, 'groupId': '', 'partitionId': None,
                },
            }

    def replacement(self, **changes):
        item = dict(id='target', net='CTRL', layer=1, points=[[3.0, 10.0], [4.5, 8.0], [6.0, 10.0]])
        item.update(changes)
        return item

    def test_replaces_only_the_saved_track_and_keeps_endpoints_layer_width(self):
        board = self.ReplacementBoard()
        result = validate_repairs({'replaceLine': self.replacement()}, {'CTRL'}, board.edge, board=board)
        self.assertEqual(result['originalLine']['id'], 'target')
        self.assertEqual(len(result['lines']), 2)
        self.assertEqual(result['lines'][0][:2], ['CTRL', 1])
        self.assertEqual(result['lines'][1][:2], ['CTRL', 1])
        first, second = result['lines']
        for actual, expected in zip(first[2:], [*result['originalLine']['start'], 4.5, 8.0,
                                                result['originalLine']['widthMm']]):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(second[2:], [4.5, 8.0, *result['originalLine']['end'],
                                                 result['originalLine']['widthMm']]):
            self.assertAlmostEqual(actual, expected)

    def test_replacement_rejects_identity_endpoint_and_self_intersection_changes(self):
        board = self.ReplacementBoard()
        bad = (
            self.replacement(net='GND'),
            self.replacement(layer=2),
            self.replacement(points=[[3.01, 10], [4.5, 8], [6, 10]]),
            self.replacement(points=[[3, 10], [5, 8], [5, 12], [3, 12], [5, 8], [6, 10]]),
        )
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                validate_repairs({'replaceLine': item}, {'CTRL', 'GND'}, board.edge, board=board)

    def test_replacement_rejects_locked_or_branched_track(self):
        board = self.ReplacementBoard()
        board.pcb[('LINE', 'target')]['locked'] = True
        with self.assertRaises(ValueError):
            validate_repairs({'replaceLine': self.replacement()}, {'CTRL'}, board.edge, board=board)
        board.pcb[('LINE', 'target')]['locked'] = False
        board.pcb[('LINE', 'branch')] = {
            'netName': 'CTRL', 'layerId': 1, 'startX': 177.165354,
            'startY': -354.330709, 'endX': 177.165354, 'endY': -433.070866,
            'width': 5.905512, 'locked': False, 'groupId': '', 'partitionId': None,
        }
        with self.assertRaises(ValueError):
            validate_repairs({'replaceLine': self.replacement()}, {'CTRL'}, board.edge, board=board)


class VerificationReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.project = self.workspace / 'boardkit-test' / 'BanyuDesign' / 'BanyuDesign.eprj3'
        self.project.parent.mkdir(parents=True)
        self.project.write_text('{}', encoding='utf-8')
        self.current = {
            'pcb': 'pcb/PCB1.epcb2',
            'files': {
                'pcb/PCB1.epcb2': 'a' * 64,
                'sch/main.esch2': 'b' * 64,
            },
        }

    @staticmethod
    def report(state='passed', count=0):
        violations = []
        if count:
            violations = [{
                'errorType': 'No Connection',
                'obj1': 'via-id',
                'obj1Type': 'Via',
                'net': 'GND',
                'position': {'x': 866.14, 'y': -507.87},
                'layerIds': [12],
            }]
        return {
            'erc': [],
            'errors': [],
            'detailed': {
                'state': state,
                'totalCount': count,
                'checkedAt': 1798003441319,
                'failedItems': count,
                'groups': [{'name': name, 'count': count if name == 'Connection Error' else 0}
                           for name in sorted(DRC_GROUPS)],
                'violations': violations,
            },
        }

    def write_report(self, report=None):
        path = self.project.parent.parent / 'verify.json'
        path.write_text(json.dumps(report or self.report()), encoding='utf-8')
        return path

    def test_local_project_revision_requires_repair_evidence(self):
        self.assertEqual(required_evidence({'passed': False}), EVIDENCE)
        self.assertEqual(required_evidence({'changeType': 'localized_project_revision'}),
                         EVIDENCE | REPAIR_EVIDENCE)
        self.assertEqual(required_evidence({'resumedFrom': 'boardkit-source'}),
                         EVIDENCE | REPAIR_EVIDENCE)

    def test_missing_fingerprint_is_unverified(self):
        self.write_report()
        result = inspect_report(self.project, self.workspace, self.current)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['currentPcbSha256'], 'a' * 64)

    def test_stamped_current_report_without_reopen_is_unverified(self):
        path = self.write_report()
        stamp_report_fingerprints(path, self.current)
        result = inspect_report(self.project, self.workspace, self.current)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['reportProjectSha256'], project_fingerprint(self.current['files']))
        self.assertEqual(result['reportPcbSha256'], 'a' * 64)

    def test_changed_pcb_or_project_marks_report_stale(self):
        path = self.write_report()
        stamp_report_fingerprints(path, self.current)
        changed_pcb = {'pcb': self.current['pcb'], 'files': dict(self.current['files'])}
        changed_pcb['files'][self.current['pcb']] = 'c' * 64
        self.assertEqual(inspect_report(self.project, self.workspace, changed_pcb)['status'], 'stale')
        changed_schematic = {'pcb': self.current['pcb'], 'files': dict(self.current['files'])}
        changed_schematic['files']['sch/main.esch2'] = 'd' * 64
        self.assertEqual(inspect_report(self.project, self.workspace, changed_schematic)['status'], 'stale')

    def test_stamped_failed_report_preserves_concrete_drc_sample(self):
        path = self.write_report(self.report(state='failed', count=1))
        stamp_report_fingerprints(path, self.current)
        result = inspect_report(self.project, self.workspace, self.current)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['drcTotal'], 1)
        self.assertEqual(result['samples'][0]['net'], 'GND')
        self.assertAlmostEqual(result['samples'][0]['x'], 22.0, places=2)

    def test_cli_runtime_error_cannot_report_pass(self):
        path = self.write_report()
        stamp_report_fingerprints(path, self.current)
        (path.parent / 'run.json').write_text(json.dumps({'error': 'RuntimeError: CLI failed', 'current': 'verify'}), encoding='utf-8')
        result = inspect_report(self.project, self.workspace, self.current)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['cliError']['type'], 'RuntimeError')

    def test_malformed_report_is_unavailable(self):
        path = self.write_report()
        path.write_text('{', encoding='utf-8')
        self.assertEqual(inspect_report(self.project, self.workspace, self.current)['status'], 'unavailable')


class MpcRouteTests(unittest.TestCase):
    class FakeBoard:
        def __init__(self):
            self.edge = box(0, 0, 20, 12)
            self.parts = {}
            self.pcb = {
                ('RULE', '["RULE","SAFE","default"]'): {
                    'ruleState': 'DEFAULT',
                    'ruleContext': {'isForAll': 'ALL', 'safeSpacing': [
                        {'layerId': 1, 'isOpen': True, 'content': [[4.0], [6.0, 6.0]]},
                    ]},
                },
                ('RULE', '["RULE","TRACK","default"]'): {
                    'ruleState': 'DEFAULT',
                    'ruleContext': {'track': {'isOpen': True, 'content': [
                        {'layerId': 1, 'stroMin': 5.0, 'stroDef': 10.0, 'stroMax': 100.0},
                    ]}},
                },
                ('LINE', 'same-net'): {
                    'netName': 'CTRL', 'layerId': 1, 'startX': 118.110236, 'startY': -393.700787,
                    'endX': 236.220472, 'endY': -393.700787, 'width': 10.629921,
                    'locked': False, 'groupId': '', 'partitionId': None,
                },
                ('LINE', 'blocking'): {
                    'netName': 'OTHER', 'layerId': 1, 'startX': 177.165354, 'startY': -334.645669,
                    'endX': 177.165354, 'endY': -452.755906, 'width': 10.629921,
                },
            }

        def obstacles(self, _):
            from shapely.geometry import LineString
            for (kind, identifier), row in self.pcb.items():
                if kind == 'LINE':
                    yield ('trace', identifier, row['netName'], row['layerId'],
                           LineString(((row['startX']*.0254, -row['startY']*.0254),
                                       (row['endX']*.0254, -row['endY']*.0254)))
                           .buffer(row['width']*.0254/2))

    def test_route_observes_rule_and_same_net_endpoints(self):
        board = self.FakeBoard()
        result = plan_route(board, 'CTRL', (3, 10), (6, 10), .27)
        self.assertEqual(result['status'], 'planned')
        self.assertEqual(result['layer'], 1)
        self.assertAlmostEqual(result['clearanceMm'], .1524)
        self.assertTrue(result['requiresNativeCheck'])
        self.assertFalse(result['fabricationApproved'])

    def test_route_refuses_unknown_endpoint_layer_rules_or_width(self):
        board = self.FakeBoard()
        self.assertEqual(plan_route(board, 'CTRL', (4, 9), (6, 10), .27)['status'], 'unroutable')
        del board.pcb[('RULE', '["RULE","SAFE","default"]')]
        self.assertEqual(plan_route(board, 'CTRL', (3, 10), (6, 10), .27)['status'], 'unroutable')
        board.pcb[('RULE', '["RULE","SAFE","default"]')] = {
            'ruleState': 'DEFAULT',
            'ruleContext': {'isForAll': 'ALL', 'safeSpacing': [
                {'layerId': 1, 'isOpen': True, 'content': [[4.0], [6.0, 6.0]]},
            ]},
        }
        self.assertEqual(plan_route(board, 'CTRL', (3, 10), (6, 10), .05)['status'], 'unroutable')

    def test_route_rejects_invalid_or_infinite_inputs(self):
        board = self.FakeBoard()
        for start, width in (((float('inf'), 10), .27), ((3, 10), float('nan')),
                             ((3, 10), 10 ** 500)):
            with self.subTest(start=start, width=repr(width)):
                self.assertEqual(plan_route(board, 'CTRL', start, (6, 10), width)['status'], 'unroutable')


if __name__ == '__main__':
    unittest.main()
