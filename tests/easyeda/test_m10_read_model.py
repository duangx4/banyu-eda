"""Compare saved projects against frozen M10 read-model facts."""
import argparse
from collections import Counter
from hashlib import sha256
import importlib
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXPECTED = HERE / "m10-read-model.json"
PUBLIC_555 = Path("practice/555-breathing/native-checked/v1/Breathe/Breathe.eprj3")
PLAN_FIELDS = ("root", "project", "pcb", "files", "pcbId", "sheetId", "excludedPanelCount")
FILE_SUFFIXES = {".eprj3", ".epcb2", ".esch2", ".ecfg", ".epan2"}


def file_manifest(root):
    return {path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def canonical(value):
    if type(value) is float and value == 0:
        return 0.0
    if isinstance(value, list):
        return [canonical(item) for item in value]
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in value.items()}
    return value


def digest(value):
    data = json.dumps(canonical(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def summarize_records(records):
    ordered = [[kind, ident, row] for (kind, ident), row in records.items()]
    ordered.sort(key=lambda row: (row[0], row[1] is not None, row[1] or ""))
    return {"countByType": dict(Counter(row[0] for row in ordered)), "sha256": digest(ordered)}


def project_summary(path, observe, extract, fingerprint, *, legacy):
    before = file_manifest(path.parent)
    plan, inventory, board = observe(path)
    raw = extract(path, plan["pcbId"])
    after = file_manifest(path.parent)
    if before != after:
        raise AssertionError(f"source changed during read: {path}")
    included = {name: value for name, value in before.items() if Path(name).suffix.lower() in FILE_SUFFIXES}
    if included != plan["files"]:
        raise AssertionError(f"reader file set disagrees with filesystem: {path}")
    if Path(plan["root"]) != path.parent or plan["project"] != path.name:
        raise AssertionError(f"resolved project identity disagrees with selected input: {path}")
    plan_original = {key: plan[key] for key in PLAN_FIELDS}
    plan_digest = sha256(json.dumps(plan_original, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if plan["planId"] != plan_digest:
        raise AssertionError(f"read planId changed its M10 hashing contract: {path}")
    identity = raw["identity"]
    if not legacy:
        for key in ("boardId", "schematicId"):
            if plan[key] != identity[key]:
                raise AssertionError(f"plan and saved identity differ for {key}: {path}")
    if board.digest != included[plan["pcb"]] or raw["pcbSha256"] != board.digest:
        raise AssertionError(f"saved PCB digest disagrees with project manifest: {path}")
    if fingerprint(plan["files"]) != digest(included):
        raise AssertionError(f"project fingerprint disagrees with filesystem: {path}")

    objects = raw["objects"]
    pads = sorted([obj["ref"], obj["pin"], obj["padId"], obj["net"]]
                  for obj in objects if obj["kind"] == "pad")
    return {
        "plan": {key: value for key, value in plan_original.items() if key != "root"},
        "sourceManifest": before,
        "projectFingerprint": fingerprint(plan["files"]),
        "savedPcbSha256": board.digest,
        "inventory": {
            "sha256": digest(inventory),
            "components": inventory["components"],
            "boardBoundsMm": inventory["boardBoundsMm"],
        },
        "pcbRecords": summarize_records(board.pcb),
        "footprints": {
            "count": len(board.footprints),
            "recordCountByType": dict(Counter(kind for records in board.footprints.values() for kind, _ in records)),
            "sha256": digest({name: summarize_records(records) for name, records in board.footprints.items()}),
        },
        "extract": {
            "sha256": digest(raw),
            "identity": identity,
            "units": raw["units"],
            "boardBoundsMm": canonical(raw["boardBounds"]),
            "layerIds": [row["id"] for row in raw["layers"]],
            "layersSha256": digest(raw["layers"]),
            "copperLayers": raw["copperLayers"],
            "objectCountByKind": dict(Counter(row["kind"] for row in objects)),
            "objectsSha256": digest(objects),
            "padNetSha256": digest(pads),
            "nets": raw["nets"],
            "excludedPanelCount": raw["excludedPanelCount"],
        },
    }


def capture(code_root, cases, *, legacy):
    sys.path.insert(0, str(code_root))
    read_module = importlib.import_module(
        "tools.boardkit.desk_workspace" if legacy else "src.banyu.workspace.project")
    extract_module = importlib.import_module("tools.boardkit.m8_extract")
    fingerprint_module = importlib.import_module("tools.boardkit.mcp_verification")
    for module in (read_module, extract_module, fingerprint_module):
        if not Path(module.__file__).resolve().is_relative_to(code_root):
            raise AssertionError(f"module loaded from unexpected location: {module.__file__}")
    return {name: project_summary(Path(path), read_module.observation_snapshot, extract_module.extract,
                                  fingerprint_module.project_fingerprint, legacy=legacy)
            for name, path in cases.items()}


def run_reader(root, cases, *, legacy):
    command = [sys.executable, "-B", "-X", "utf8", str(HERE / "test_m10_read_model.py"),
               "--worker", str(root), "--cases", json.dumps(cases)]
    if legacy:
        command.append("--legacy-reader")
    stdout = subprocess.check_output(command, cwd=root, encoding="utf-8")
    return json.loads(stdout)


def make_cases(folder, public_root):
    sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
    from generate_indicators import generate

    boards = generate(folder / "indicators")
    panel = folder / "indicators-panel"
    copytree(boards["baseline"].parent, panel)
    # Excluded panel contents deliberately are not a valid saved design.
    (panel / "Test-panel.epan2").write_bytes(b"Synthetic panel inclusion marker\n")
    public = public_root / PUBLIC_555
    return {
        "public-555": str(public),
        "indicators-baseline": str(boards["baseline"]),
        "indicators-widen-5v": str(boards["widen-5v"]),
        "indicators-widen-3v3": str(boards["widen-3v3"]),
        "indicators-panel": str(panel / boards["baseline"].name),
    }


def check_panel(reader_result):
    base = reader_result["indicators-baseline"]
    panel = reader_result["indicators-panel"]
    if (panel["extract"]["excludedPanelCount"] != 1
        or panel["projectFingerprint"] == base["projectFingerprint"]
        or panel["savedPcbSha256"] != base["savedPcbSha256"]
        or panel["pcbRecords"] != base["pcbRecords"]
        or panel["extract"]["objectsSha256"] != base["extract"]["objectsSha256"]):
        raise AssertionError("excluded panel must affect project identity without changing PCB objects")


def read_cases(code_root, *, legacy):
    with TemporaryDirectory() as temp:
        cases = make_cases(Path(temp).resolve(), code_root)
        result = run_reader(code_root, cases, legacy=legacy)
    check_panel(result)
    return result


class ReadModelContract(unittest.TestCase):
    def test_migrated_reader_matches_m10(self):
        self.maxDiff = None
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        self.assertEqual(read_cases(ROOT, legacy=False), expected["cases"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-root", type=Path, help="recheck the frozen summary using the specified M10 tree")
    parser.add_argument("--write-baseline", action="store_true", help="replace the checked-in summary from --legacy-root")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--cases", help=argparse.SUPPRESS)
    parser.add_argument("--legacy-reader", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(capture(args.worker.resolve(), json.loads(args.cases), legacy=args.legacy_reader)))
        return
    if args.write_baseline and not args.legacy_root:
        parser.error("--write-baseline requires --legacy-root")
    if not args.legacy_root:
        unittest.main(argv=[sys.argv[0]])
        return

    legacy_root = args.legacy_root.resolve()
    actual = read_cases(legacy_root, legacy=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=legacy_root, encoding="utf-8").strip()
    if args.write_baseline:
        payload = json.dumps({"legacyRevision": revision, "cases": actual}, indent=2, sort_keys=True) + "\n"
        EXPECTED.write_bytes(payload.encode("utf-8"))
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    check = unittest.TestCase()
    check.maxDiff = None
    check.assertEqual(actual, expected["cases"])
    print(f"M10 read-model contract matched {len(actual)} cases ({revision})")


if __name__ == "__main__":
    main()
