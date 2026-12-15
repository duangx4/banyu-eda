"""Exercise archive isolation without a native project or running EDA client."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import revision


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.object(revision, 'OUT', root / 'candidate'))
        base = root / 'original'
        base.mkdir()
        self.pcb = Path(revision.NAME) / 'pcb/PCB1.epcb2'
        self.working = base / self.pcb
        self.working.parent.mkdir(parents=True)
        self.working.write_bytes(b'working copy')
        self.archive = base / 'review.zip'
        (base / 'board.json').write_text('{}')
        (base / 'final.json').write_text(json.dumps({'all': {}}))
        files = {}
        with ZipFile(self.archive, 'x') as z:
            for path in (revision.NAME + '.eprj3', 'pcb/PCB1.epcb2', 'sch/Schematic1/P1.esch2',
                         'sch/Schematic1/Schematic1.ecfg'):
                files[Path(path).name] = sha256(path.encode()).hexdigest()
                z.writestr(revision.NAME + '/' + path, path)
            z.writestr('review/verification.json', json.dumps(dict(files=files, erc=0, strictDrc=0)))
            for name in ('BOM.csv', 'Gerber.zip', 'audit.json', 'stackup.json'):
                z.writestr('review/' + name, name)
        self.args = ('original/review.zip', 'audit.json', files['PCB1.epcb2'], sha256(self.archive.read_bytes()).hexdigest())

    def baseline(self):
        return revision.frozen_review(*self.args, parts_hash=sha256(b'{}').hexdigest())

    def test_uses_archive_without_replacing_working_copy(self):
        base = self.baseline()
        self.assertEqual((base / self.pcb).read_bytes(), b'pcb/PCB1.epcb2')
        self.assertEqual(self.working.read_bytes(), b'working copy')
        self.assertEqual(base, self.baseline())

    def test_recheck_changed_baseline(self):
        base = self.baseline()
        for path, message in [(self.pcb, 'PCB1.epcb2'), ('Gerber.zip', 'Gerber.zip'),
                              ('board.json', 'part readback')]:
            with self.subTest(path=path):
                file = base / path
                original = file.read_bytes()
                file.write_bytes(b'{"changed":true}')
                with self.assertRaisesRegex(ValueError, message):
                    self.baseline()
                file.write_bytes(original)

    def test_changed_zip_rejected_even_when_copy_exists(self):
        self.baseline()
        self.archive.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'frozen review package'):
            self.baseline()
