"""Exercise review failures without a gateway, an editor or a writable original."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review
from preview import preview
from review import decide, prepare, read_json, save, timing

DOCTOR = {"bridgeVersion": "fixture", "connected": True, "versionMatch": True}


def fake_export(project, target, report):
    shutil.copyfile(timing.BASELINE.parent / "BOM.csv", target / "BOM.csv")
    report["sessions"].append({"sessionId": "inspect", "closed": True})


class ReviewTests(unittest.TestCase):
    def setUp(self):
        review.RUNS.mkdir(exist_ok=True)
        folder = TemporaryDirectory(prefix="omp-preview-test-", dir=review.RUNS)
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name) / "ready"
        self.request = read_json(review.ROOT / "cases/555-r4/request.json")
        self.doctor = self.enter_patch("cli", return_value=DOCTOR)
        self.export = self.enter_patch("export", side_effect=fake_export)
        self.write = self.enter_patch("run_editor", side_effect=AssertionError("Unexpected write"))

    def enter_patch(self, name, **kwargs):
        scoped = patch.object(timing, name, **kwargs)
        self.addCleanup(scoped.stop)
        return scoped.start()

    def ready(self):
        self.assertEqual(prepare(self.request, self.directory)["status"], "awaiting_confirmation")
        self.assertFalse((self.directory / "v2").exists())
        return read_json(self.directory / "review.json")["sha256"]

    def test_clarification_does_not_start_editor(self):
        result = preview({**self.request, "targetPeriodSeconds": None}, self.directory)
        self.assertEqual(result["status"], "clarify")
        self.doctor.assert_not_called()
        self.assertFalse(self.directory.exists())

    def test_unavailable_part_does_not_make_review(self):
        result = prepare({**self.request, "targetPeriodSeconds": 10}, self.directory)
        self.assertEqual(result["status"], "blocked")
        self.assertFalse((self.directory / "review.json").exists())
        self.assertFalse((self.directory / "v2").exists())

    def test_wrong_digest_and_rejection(self):
        sha = self.ready()
        with self.assertRaises(ValueError):
            decide(self.directory, "0" * 64, approve=True)
        self.assertEqual(decide(self.directory, sha, approve=False)["stage"], "rejected")
        with self.assertRaises(FileExistsError):
            decide(self.directory, sha, approve=True)
        self.assertFalse((self.directory / "v2").exists())

    def test_copied_review_cannot_be_used_in_another_run(self):
        sha = self.ready()
        other = self.directory.with_name("other")
        shutil.copytree(self.directory, other)
        with self.assertRaises(ValueError):
            decide(other, sha, approve=True)

    def test_stale_baseline(self):
        sha = self.ready()
        with patch.object(timing, "baseline_hashes", return_value={"different": "version"}):
            report = decide(self.directory, sha, approve=True)
        self.assertEqual(report["stage"], "baseline_integrity")
        self.assertFalse((self.directory / "v2").exists())

    def test_plan_request_and_snapshot_must_match(self):
        for index, name in enumerate(("request.json", "plan.json", "v1/BOM.csv", "v1/Breathe/Breathe.eprj3")):
            with self.subTest(name=name):
                self.directory = self.directory.with_name(f"case-{index}")
                sha = self.ready()
                path = self.directory / name
                if name.endswith(".json"):
                    save(path, {**read_json(path), "targetPeriodSeconds": 4.1})
                else:
                    path.write_bytes(b"changed")
                report = decide(self.directory, sha, approve=True)
                self.assertEqual(report["stage"], "revalidate")
                self.assertFalse((self.directory / "v2").exists())

    def test_editor_version_changed(self):
        sha = self.ready()
        self.doctor.return_value = {**DOCTOR, "bridgeVersion": "newer"}
        self.assertEqual(decide(self.directory, sha, approve=True)["stage"], "revalidate")
        self.assertFalse((self.directory / "v2").exists())

    def test_save_timeout_cannot_repeat(self):
        sha = self.ready()
        self.write.side_effect = subprocess.TimeoutExpired("fixture", 10)
        report = decide(self.directory, sha, approve=True)
        self.assertEqual(report["stage"], "apply")
        self.assertFalse(report["passed"])
        with self.assertRaises(FileExistsError):
            decide(self.directory, sha, approve=True)
        self.write.assert_called_once()

    def test_incomplete_bom_is_rejected_before_planning(self):
        with patch.object(timing, "bom", return_value=(0, {})):
            with self.assertRaisesRegex(ValueError, "BOM"):
                prepare(self.request, self.directory)
        self.assertFalse((self.directory / "review.json").exists())


if __name__ == "__main__":
    unittest.main()
