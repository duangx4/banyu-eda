'''Three native snapshots, including independently regenerated line identifiers.'''
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_layout import fixture, row
from tools.boardkit import handoff as h
from tools.boardkit.handoff_report import bend_probe


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.files = [fixture(self.root/name) for name in ('base','current','candidate')]
        self.base,self.current,self.candidate = self.files
        self.track = dict(layerId=1,startX=120,startY=-100,endX=120,endY=-160,width=4,netName='BUS')

    def write(self,path,extra):
        path.write_bytes(path.read_bytes()+extra.encode())

    def test_reverted_track_and_exit_code(self):
        self.write(self.current,row('LINE','line',**dict(self.track,width=6)))
        before = [p.read_bytes() for p in self.files]
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(h.main(['inspect',*map(str,self.files)]),2)
        self.assertEqual(json.loads(output.getvalue())['conflicts'],['BUS'])
        self.assertEqual(before,[p.read_bytes() for p in self.files])

    def test_new_ids_reverse_and_split_are_not_edits(self):
        self.write(self.current,row('LINE','line')+row('LINE','a',**dict(self.track,endY=-130))+
                   row('LINE','b',**dict(self.track,startY=-160,endY=-130)))
        self.assertEqual(h.inspect_files(self.files)['protected'],[])

    def test_pin_move_conflict(self):
        self.files[1] = fixture(self.root/'moved',x=110)
        self.assertEqual(h.inspect_files(self.files)['partConflicts'],['ABC19'])

    def test_adjacent_edits(self):
        self.write(self.current,row('LINE','line',**dict(self.track,layerId=2)))
        self.candidate.write_bytes(self.current.read_bytes())
        self.write(self.candidate,row('LINE','other',**dict(self.track,netName='NEXT')))
        result = h.inspect_files(self.files)
        self.assertEqual((result['status'],result['protected'],result['changed']),('no_overlap',['BUS'],['NEXT']))

    def test_block_unknown_layer(self):
        self.write(self.current,row('LAYER','15',layerType='SIGNAL',use=True))
        with self.assertRaisesRegex(ValueError,'内层'):
            h.inspect_files(self.files)

    def test_hole_change_and_duplicate(self):
        via = ['NET',2,4,.3,.6]
        for new in ([],[via,via],[via[:-2]+[.2,.6]],[via[:-1]+[.7]]):
            self.assertEqual(h.changed(([],[via]),([],new)),['NET'])

    def test_bend_offset_is_not_length_or_clearance(self):
        a = [['A',1,0,0,0,.2,.18],['A',1,0,.2,1,1.2,.18],['A',1,1,1.2,1,2,.18]]
        b = [['A',1,0,0,1,1,.18],['A',1,1,1,1,2,.18]]
        self.assertEqual(bend_probe(a,b,'A')['mm'],.14142)
        self.assertEqual(bend_probe(a,a,'A')['mm'],0)
        self.assertIsNone(bend_probe(a,[],'A'))

    def test_preflight(self):
        self.assertFalse(h.verdict(['A'],['V12'],True)['reasons'])
        self.assertTrue(h.verdict(['A'],['V12'],False)['reasons'])
        self.assertTrue(h.verdict(['A'],['V12','B'],True)['reasons'])
        self.assertTrue(h.verdict(['A'],[],True)['reasons'])
        self.assertEqual(h.verdict(['A'],['V12','A'],True)['conflicts'],['A'])

    def test_stale_confirmation_never_opens_eda(self):
        with patch.object(h.inlet,'execute',side_effect=AssertionError('unexpected editor call')):
            with self.assertRaisesRegex(ValueError,'方案已变化'):
                h.resume(None,None,{'planId':'new'},'old')

    def test_no_input_paths_in_build(self):
        for path in ('../boardkit-test','boardkit-../test','C:/project',''):
            with self.assertRaises(ValueError):
                h.Revision.read(path)
