import unittest
import xml.etree.ElementTree as ET

from .m8_query import query


class BoardQueryTests(unittest.TestCase):
    def setUp(self):
        self.board = {
            "units": "mil", "coordinates": {"xAxis": "right", "yAxis": "up"},
            "pcbId": "sample", "pcbSha256": "fingerprint",
            "objects": [
                {"kind": "pad", "id": "p2", "net": "sig", "bbox": [19, 19, 21, 21],
                 "x": 20, "y": 20, "layer": 1, "ref": "U2", "pin": "1"},
                {"kind": "pad", "id": "p1", "net": "sig", "bbox": [-1, -1, 1, 1],
                 "x": 0, "y": 0, "layer": 1, "ref": "U1", "pin": "2"},
                {"kind": "pad", "id": "unknown", "net": "sig", "bbox": None},
                {"kind": "pad", "id": "other", "net": "gnd", "bbox": [-1, -1, 1, 1]},
                {"kind": "trace", "id": "a", "net": "sig", "bbox": [0, 0, 20, 20],
                 "start": [0, 0], "end": [20, 20], "layer": 1, "width": 2},
                {"kind": "trace", "id": "b", "net": "sig", "bbox": [0, 0, 0, 10],
                 "start": [0, 0], "end": [0, 10], "layer": 1, "width": 2},
                {"kind": "trace", "id": "c", "net": "sig", "bbox": [0, 0, 10, 0],
                 "start": [0, 0], "end": [10, 0], "layer": 2, "width": 2},
            ],
        }

    def test_combined_filter_pagination_and_snapshot_identity(self):
        first = query(self.board, net="sig", kind="pad", limit=1)
        second = query(self.board, net="sig", kind="pad", limit=1, offset=first["next_offset"])
        self.assertEqual([first["objects"][0]["id"], second["objects"][0]["id"]], ["p1", "p2"])
        self.assertEqual(first["total"], 3)
        page = query(self.board, net="sig", region=[1, 1, 1, 1], kind="pad")
        self.assertEqual([obj["id"] for obj in page["objects"]], ["p1"])
        self.assertEqual(page["unlocatedCount"], 1)
        self.assertEqual(page["pcbSha256"], "fingerprint")
        self.assertEqual(query(self.board, net="gnd", object_id="p1")["objects"], [])

    def test_whole_net_membership_and_layer_specific_inference(self):
        result = query(self.board, net="sig", object_id="p1")["net_topology"]
        self.assertEqual(result["padCount"], 3)
        self.assertEqual(result["traceCount"], 3)
        self.assertEqual(result["endpoints"][0]["coincidentTraceEnds"], 2)
        self.assertEqual(result["geometricInference"]["branchPointCount"], 0)
        self.board["objects"][-1]["layer"] = 1
        result = query(self.board, net="sig", object_id="p1")["net_topology"]
        self.assertEqual(result["geometricInference"]["branchPointCount"], 1)
        self.assertEqual(result["endpoints"][0]["coincidentTraceEnds"], 3)

    def test_svg_shares_dimensions_across_pages_and_excludes_untrusted_markup(self):
        self.board["objects"][1]["id"] = '<script href="javascript:evil"/>'
        kwargs = {"net": "sig", "region": [-2, -3, 25, 30], "limit": 1, "include_svg": True}
        first = query(self.board, **kwargs)
        second = query(self.board, offset=1, **kwargs)
        ns = "{http://www.w3.org/2000/svg}"
        svg = ET.fromstring(first["svg"])
        self.assertEqual(svg.attrib["viewBox"], "-2.0 -30.0 27.0 33.0")
        self.assertEqual(svg.attrib["viewBox"], ET.fromstring(second["svg"]).attrib["viewBox"])
        self.assertEqual(svg.find(ns + "g").attrib["transform"], "scale(1 -1)")
        self.assertIsNotNone(svg.find(f"{ns}g/{ns}rect"))
        self.assertNotIn("javascript:", first["svg"])

    def test_native_y_down_snapshot_does_not_flip_svg_geometry(self):
        board = {
            "units": "mil", "coordinates": {"xAxis": "right", "yAxis": "down"},
            "pcbId": "native", "pcbSha256": "fingerprint",
            "objects": [{"kind": "pad", "id": "p", "bbox": [10, 20, 14, 26],
                         "x": 12, "y": 23, "layer": 1, "net": "sig"}],
        }
        result = query(board, kind="pad", region=[8, 18, 16, 28], include_svg=True)
        svg = ET.fromstring(result["svg"])
        self.assertEqual(svg.attrib["viewBox"], "8.0 18.0 8.0 10.0")
        self.assertNotIn("transform", svg.find("{http://www.w3.org/2000/svg}g").attrib)
        self.assertEqual(result["svgGeometry"]["boardYToSvgY"], 1)

    def test_invalid_query_arguments(self):
        for kwargs in ({"region": [0, 0, 0]}, {"region": [0, 0, -1, -1]},
                       {"region": [False, 0, 0, 0]}, {"region": [0, 0, float("inf"), 0]},
                       {"limit": 0}, {"limit": 251}, {"offset": True}, {"offset": -1},
                       {"net": []}, {"include_svg": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                query(self.board, **kwargs)


if __name__ == "__main__":
    unittest.main()
