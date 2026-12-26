"""Validate hand-annotated answers against generated saved data and the saved-project readers."""
from collections import defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from generate_indicators import generate
from src.banyu.workspace.project import observation_inventory
from src.banyu.pcb.extract import extract
from src.banyu.pcb.paths import path_evidence, PathPair
from src.banyu.verification.track_width import compare


ANSWERS = json.loads((Path(__file__).parent / "indicators" / "expected.json").read_text(encoding="utf-8"))


def saved_records(path):
    records = {}
    document = None
    for line in path.read_text(encoding="utf-8").splitlines():
        header, body = map(json.loads, line.removesuffix("|").split("||", 1))
        if header["type"] == "DOCHEAD":
            document = body["uuid"]
        key = document, header["type"], header.get("id")
        if key in records:
            raise AssertionError(f"duplicate fixture record: {key}")
        records[key] = body
    return records


def schematic_connections(sheet):
    records = saved_records(sheet)
    page = ANSWERS["identity"]["sheetId"]
    pins_by_symbol = defaultdict(list)
    labels = {}
    designators = {}
    for (document, kind, ident), row in records.items():
        if kind == "PIN":
            pin = records[document, "ATTR", f"{ident}-number"]["value"]
            pins_by_symbol[row["partId"]].append((pin, row["x"], row["y"]))
        elif document == page and kind == "ATTR":
            if row["key"] == "NET":
                labels[row["parentId"]] = row["value"]
            elif row["key"] == "Designator":
                designators[row["parentId"]] = row["value"]
    nodes = defaultdict(set)
    for (document, kind, _), row in records.items():
        if document == page and kind == "LINE":
            net = labels[row["lineGroup"]]
            nodes[row["startX"], row["startY"]].add(net)
            nodes[row["endX"], row["endY"]].add(net)
    pins = defaultdict(list)
    for (document, kind, ident), row in records.items():
        if document == page and kind == "COMPONENT":
            for pin, dx, dy in pins_by_symbol[row["partId"]]:
                net, = nodes[row["x"] + dx, row["y"] + dy]
                pins[net].append(f"{designators[ident]}.{pin}")
    return {net: sorted(names) for net, names in pins.items()}


class IndicatorFixtureTest(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.projects = generate(work / "projects")
        self.baseline = self.projects["baseline"]

    def test_u01_read_only_connections_and_exact_feed_paths(self):
        inventory, _ = observation_inventory(self.baseline)
        snapshot = extract(self.baseline, ANSWERS["identity"]["pcbId"])
        for key, wanted in ANSWERS["identity"].items():
            self.assertEqual(snapshot["identity"][key], wanted)
        self.assertEqual(snapshot["boardBounds"], ANSWERS["boardBoundsMm"])
        pads = defaultdict(list)
        for obj in snapshot["objects"]:
            if obj["kind"] == "pad":
                pads[obj["net"]].append(f"{obj['ref']}.{obj['pin']}")
        self.assertEqual({net: sorted(pins) for net, pins in pads.items()}, ANSWERS["connections"])
        footprints = {row["ref"]: row["footprintId"] for row in snapshot["objects"] if row["kind"] == "component"}
        self.assertEqual(footprints, ANSWERS["footprintsByRef"])
        sheet = self.baseline.parent / "sch/Main/Indicators.esch2"
        self.assertEqual(schematic_connections(sheet), ANSWERS["connections"])
        for task in ANSWERS["tasks"].values():
            pair = PathPair(start=task["sourcePin"], end=task["loadPin"])
            route, = path_evidence(snapshot, [pair])
            self.assertEqual(route["reason"], "saved_centerlines")
            self.assertEqual(route["narrowestTraceIds"], [task["trace"]])
            self.assertEqual(route["minTraceWidthMil"], task["beforeMil"])
        after, _ = observation_inventory(self.baseline)
        self.assertEqual(after["files"], inventory["files"])

    def test_u03_each_positive_only_changes_authorized_field_and_each_negative_hits_other_feed(self):
        before = extract(self.baseline)
        root = self.baseline.parent
        pcb_name = "pcb/Indicators.epcb2"
        old_records = saved_records(root / pcb_name)
        board_id = ANSWERS["identity"]["pcbId"]
        outline = ANSWERS["protected"]["outline"]
        self.assertIn((board_id, "POLY", outline), old_records)
        locked = ANSWERS["protected"]["lockedTrace"]
        self.assertTrue(old_records[board_id, "LINE", locked]["locked"])
        self.assertTrue(old_records[board_id, "COMPONENT", "pcb-" + ANSWERS["protected"]["lockedPart"]]["locked"])

        for task in ANSWERS["tasks"].values():
            for candidate, changed_trace in ((task["accept"], task["trace"]), (task["reject"], task["wrongTrace"])):
                with self.subTest(candidate=candidate):
                    project = self.projects[candidate]
                    new_root = project.parent
                    new_records = saved_records(new_root / pcb_name)
                    for name in ANSWERS["protected"]["unchangedFiles"]:
                        self.assertEqual((root / name).read_bytes(), (new_root / name).read_bytes())
                    self.assertEqual(old_records.keys(), new_records.keys())
                    trace = board_id, "LINE", changed_trace
                    self.assertEqual(
                        {key for key in old_records if old_records[key] != new_records[key]}, {trace})
                    self.assertEqual(new_records[trace], dict(old_records[trace], width=task["afterMil"]))
                    original = old_records[board_id, "LINE", task["trace"]]
                    self.assertEqual(original["netName"], task["net"])
                    self.assertEqual(original["layerId"], task["layer"])
                    self.assertEqual(original["width"], task["beforeMil"])
                    self.assertEqual([[original["startX"], original["startY"]],
                                      [original["endX"], original["endY"]]], task["pathMil"])
                    rule_review = compare(before, extract(project))
                    self.assertEqual(rule_review["reference"]["minMil"], ANSWERS["protected"]["defaultTrackMinimumMil"])
                    self.assertEqual(rule_review["result"], "no_initial_violation")
                    self.assertEqual([row["id"] for row in rule_review["rows"]], [changed_trace])
                    self.assertEqual(changed_trace == task["trace"], candidate == task["accept"])

    def test_generated_output_is_repeatable_and_rejects_nonempty_directory(self):
        root = self.baseline.parent.parent
        with self.assertRaisesRegex(ValueError, "空输出目录"):
            generate(root)
        clone = generate(root.parent / "clone")
        for name, project in self.projects.items():
            first, second = (observation_inventory(p)[0]["files"] for p in (project, clone[name]))
            self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
