"""Portable contract tests for the read-only review projection."""
import random
import unittest
from types import SimpleNamespace

from .handoff import validate_layers, validate_observation
from .m9_evidence import review_facts
from .mcp_stdio import canonical_zeros, ReviewFacts


def review(objects, **kwargs):
    return ReviewFacts.model_validate(review_facts(
        {"objects": objects}, {"status": "stale"}, **kwargs))


class ReviewContract(unittest.TestCase):
    def test_empty(self):
        facts = review([])
        self.assertEqual(facts.total, 0)
        self.assertIsNone(facts.nextOffset)
        self.assertEqual(facts.reportStatus, "stale")
        self.assertIn("copper fill freshness", facts.unknown)

    def test_distinct_returns_and_pagination(self):
        rows = [dict(kind="pad", id=str(i), net="A") for i in range(18)]
        rows += [dict(kind="pad", id="p", net="B"), dict(kind="pad", id="nc", net=None)]
        first = review(rows, limit=1)
        self.assertEqual((first.total, first.nextOffset), (2, 1))
        self.assertEqual((first.nets[0].padCount, len(first.nets[0].padIds)), (18, 16))
        last = review(rows, offset=first.nextOffset, limit=1)
        self.assertEqual(last.nets[0].net, "B")
        self.assertIsNone(last.nets[0].widthRangeMil)
        self.assertIsNone(last.nextOffset)

    def test_relabel_and_reorder(self):
        rng = random.Random(409)
        for i in range(20):
            net = f"N{rng.randrange(10000)}"
            rows = [dict(kind="trace", layer=layer, width=w, start=[0, 0], end=[3, 4])
                    for layer, w in [(1, 6), (1, 7), (16, 8)]]
            rows.extend([dict(kind="via"), dict(kind="copper", primitiveType="POUR", id="zone"),
                         dict(kind="poured", filledPolygonCount=2),
                         dict(kind="pad", id="a", ref=f"R{i}")])
            rng.shuffle(rows)
            item, = review([dict(o, net=net) for o in rows]).nets
            self.assertEqual(item.net, net)
            self.assertEqual(item.traceLengthMil, {"1": 10, "16": 5})
            self.assertEqual(item.widthRangeMil, [6, 8])
            self.assertEqual((item.viaCount, item.pourIds, item.savedFillFlags), (1, ["zone"], 2))

    def test_constraint_is_read_only(self):
        row = dict(layerId=1, path=[[0, 0, "L", 2, 2]], regionType="CONSTRAINT")
        board = SimpleNamespace(pcb={("REGION", "r"): row})
        validate_observation(board)
        with self.assertRaises(ValueError):
            validate_layers(board)
        row["path"] = []
        with self.assertRaises(ValueError):
            validate_observation(board)

    def test_dsh_coordinates(self):
        self.assertEqual(repr(canonical_zeros({"v": [-0.0, False, -1.0]})),
                         "{'v': [0.0, False, -1.0]}")
