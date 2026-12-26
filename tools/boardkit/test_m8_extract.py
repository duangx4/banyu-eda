"""Focused regression checks for M8 native PCB context extraction."""
from pathlib import Path
import json
import unittest

from .m8_extract import MIL_MM, _path_points, extract
from src.banyu.easyeda.board import Layout
from .desk_workspace import project_inventory

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / 'practice/555-breathing/native-checked/v1/Breathe/Breathe.eprj3'


class ExtractTest(unittest.TestCase):
    def test_real_delivery_pads_and_board_bounds(self):
        result = extract(PROJECT)
        objects = result['objects']
        pads = [row for row in objects if row['kind'] == 'pad']
        outlines = [row for row in objects if row['kind'] == 'outline']
        self.assertEqual(result['units'], 'mil')
        self.assertEqual(result['coordinates']['yAxis'], 'down')
        self.assertGreater(len(pads), 0)
        self.assertEqual(len(result['boardBounds']), 4)
        self.assertGreater(sum(bool(row.get('bbox')) and bool(row.get('pin')) and bool(row.get('ref')) for row in pads), 0)
        self.assertTrue(all(isinstance(row['locked'], bool) for row in pads))
        self.assertTrue(outlines)
        inventory, _ = project_inventory(PROJECT)
        board = Layout((Path(inventory['root']) / inventory['pcb']).read_bytes())
        raw_layers = {json.loads(ident)[1]: row for (kind, ident), row in board.pcb.items() if kind == 'LAYER'}
        extracted_layers = {row['id']: row for row in result['layers']}
        self.assertEqual(set(extracted_layers), set(raw_layers))
        self.assertTrue(all(extracted_layers[layer_id]['name'] == raw_layers[layer_id]['layerName']
                            for layer_id in raw_layers))
        raw_stack = {json.loads(ident)[1]: row for (kind, ident), row in board.pcb.items()
                     if kind == 'LAYER_PHYS'}
        extracted_stack = {row['id']: row for row in result['layerStack']['physicalRecords']}
        self.assertEqual(set(extracted_stack), set(raw_stack))
        self.assertEqual(result['layerStack']['thicknessUnit'], 'unknown')
        self.assertTrue(all(extracted_stack[layer_id]['thickness'] == raw_stack[layer_id]['thickness']
                            for layer_id in raw_stack))
        self.assertEqual(result['netInventory']['netObjectCount'], sum(kind == 'NET' for kind, _ in board.pcb))
        self.assertEqual(result['netInventory']['namedNetCount'], len(result['nets']))
        self.assertEqual(result['netInventory']['unnamedNetObjectCount'],
                         sum(not json.loads(ident)[1] for kind, ident in board.pcb if kind == 'NET'))
        self.assertEqual(result['netInventory']['unconnectedPadCount'],
                         sum(not pad['net'] for pad in pads))
        raw_bounds = board.inventory()['boardBoundsMm']
        self.assertAlmostEqual(result['boardBounds'][0], raw_bounds[0])
        self.assertAlmostEqual(result['boardBounds'][1], -raw_bounds[3])
        self.assertAlmostEqual(result['boardBounds'][2], raw_bounds[2])
        self.assertAlmostEqual(result['boardBounds'][3], -raw_bounds[1])

    def test_rejects_stale_pcb_id(self):
        with self.assertRaisesRegex(ValueError, 'PCB ID'):
            extract(PROJECT, 'stale')

    def test_components_and_pads_use_native_y_down_coordinates(self):
        result = extract(PROJECT)
        inventory, _ = project_inventory(PROJECT)
        board = Layout((Path(inventory['root']) / inventory['pcb']).read_bytes())
        components = {row['id']: row for row in result['objects'] if row['kind'] == 'component'}
        pads = [row for row in result['objects'] if row['kind'] == 'pad']
        self.assertEqual(len(components), len(board.parts))
        for part in board.parts.values():
            row = components[part['id']]
            self.assertAlmostEqual(row['x'], part['xMm'] / MIL_MM)
            self.assertAlmostEqual(row['y'], -part['yMm'] / MIL_MM)
        for part in board.parts.values():
            primitive_pads = {pad_id: area for pad_id, _, _, _, area in board.pad_primitives(part)}
            extracted = [row for row in pads if row['parentId'] == part['id']]
            self.assertEqual(len(extracted), len(primitive_pads))
            for row in extracted:
                center = primitive_pads[row['padId']].centroid
                self.assertAlmostEqual(row['x'], center.x / MIL_MM)
                self.assertAlmostEqual(row['y'], -center.y / MIL_MM)

    def test_duplicate_display_pad_numbers_keep_distinct_primitive_geometry(self):
        result = extract(PROJECT)
        pads = [row for row in result['objects'] if row['kind'] == 'pad']
        by_parent_and_pin = {}
        for row in pads:
            by_parent_and_pin.setdefault((row['parentId'], row['pin']), []).append(row)
        duplicates = [rows for rows in by_parent_and_pin.values() if len(rows) > 1]
        self.assertTrue(duplicates, 'fixture should exercise repeated displayed pad numbers')
        for rows in duplicates:
            self.assertEqual(len({row['padId'] for row in rows}), len(rows))
            self.assertEqual(len({(row['x'], row['y']) for row in rows}), len(rows))

    def test_text_objects_keep_native_fields(self):
        result = extract(PROJECT)
        texts = [row for row in result['objects'] if row['kind'] == 'string']
        self.assertTrue(texts)
        for row in texts:
            self.assertIsInstance(row['text'], str)
            self.assertIsInstance(row['x'], (int, float))
            self.assertIsInstance(row['y'], (int, float))
            self.assertIsInstance(row['rotation'], (int, float))
            self.assertIsInstance(row['fontSize'], (int, float))

    def test_board_outline_bbox_uses_all_native_vertices(self):
        result = extract(PROJECT)
        outlines = [row for row in result['objects'] if row['kind'] == 'outline']
        self.assertTrue(outlines)
        for row in outlines:
            points = [point for path in row['paths'] for point in _path_points(path)]
            self.assertAlmostEqual(row['bbox'][0], min(x for x, _ in points))
            self.assertAlmostEqual(row['bbox'][1], min(y for _, y in points))
            self.assertAlmostEqual(row['bbox'][2], max(x for x, _ in points))
            self.assertAlmostEqual(row['bbox'][3], max(y for _, y in points))

    def test_saved_pour_and_resolved_poured_records_are_distinct(self):
        import tempfile
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'Breathe'
            shutil.copytree(PROJECT.parent, folder)
            pcb = folder / 'pcb/Breathe.epcb2'
            with pcb.open('ab') as stream:
                stream.write(b'\n')
                for layer in (1, 2):
                    key = f'p{layer}'
                    path = [0, 0, 'L', 100, 0, 100, 100, 0, 0]
                    for kind, ident, data in [
                        ('POUR', key, dict(layerId=layer, netName='RETURN', path=[path])),
                        ('POURED', json.dumps(['POURED', key]), dict(pourFill=[dict(fill=True, path=[path])]))
                    ]:
                        head = dict(type=kind, ticket=5000+layer*2+int(kind=='POURED'), id=ident)
                        stream.write((json.dumps(head, separators=(',', ':'))+'||'+json.dumps(data)+'|\n').encode())
            result = extract(folder / PROJECT.name)
        pours = [row for row in result['objects'] if row['kind'] == 'copper']
        poured = [row for row in result['objects'] if row['kind'] == 'poured']
        self.assertEqual(len(pours), 2)
        self.assertEqual(len(poured), 2)
        self.assertEqual(result['copperState']['pourDefinitionCount'], 2)
        self.assertEqual(result['copperState']['resolvedPourRecordCount'], 2)
        self.assertEqual(result['copperState']['filledPolygonCount'], 2)
        self.assertEqual(result['copperState']['fillFreshness'], 'saved_cache_status_unknown')
        self.assertFalse(result['copperState']['nativeRebuildVerified'])
        self.assertFalse(result['copperState']['electricalConnectivityVerified'])
        pour_by_id = {row['id']: row for row in pours}
        for row in poured:
            source = pour_by_id[row['pourId']]
            self.assertEqual(row['net'], source['net'])
            self.assertEqual(row['layer'], source['layer'])
            self.assertGreater(row['fillObjectCount'], 0)
            self.assertGreater(row['filledPolygonCount'], 0)
            self.assertEqual(row['fillObjectCount'], len(row['fills']))


class ObservationGuardTest(unittest.TestCase):
    def test_only_round_unplated_unconnected_holes_are_observed(self):
        from types import SimpleNamespace
        from .handoff import validate_observation, validate_layers
        pad = dict(layerId=12, centerX=5, centerY=6, plated=False, netName='',
                   hole=dict(holeType='ROUND', width=80, height=80),
                   defaultPad=dict(padType='ELLIPSE', width=80, height=80))
        board = SimpleNamespace(pcb={('PAD', 'test'):pad})
        validate_observation(board)
        with self.assertRaises(ValueError):
            validate_layers(board)
        for change in (dict(plated=True), dict(netName='n'), dict(padOffsetX=1),
                       dict(hole=dict(holeType='ROUND', width=40, height=40))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_observation(SimpleNamespace(pcb={('PAD','test'):dict(pad, **change)}))

    def test_only_enabled_signal_layer_is_observed(self):
        from types import SimpleNamespace
        from .handoff import validate_observation, validate_layers
        layer = dict(layerType='SIGNAL', use=True)
        line = dict(layerId=19, netName='n', startX=1, startY=0, endX=4, endY=0, width=5)
        board = SimpleNamespace(pcb={('LAYER','["LAYER",19]'):layer, ('LINE','test'):line})
        validate_observation(board)
        with self.assertRaises(ValueError):
            validate_layers(board)
        layer['use'] = False
        with self.assertRaises(ValueError):
            validate_observation(board)
        layer.update(use=True, layerType='PLANE')
        with self.assertRaises(ValueError):
            validate_observation(board)


if __name__ == '__main__':
    unittest.main()
