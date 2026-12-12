"""Compare the two native CLI exports against the design contract and against each other."""
import argparse
import csv
import hashlib
import io
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, BadZipFile

DESIGN = Path(__file__).resolve().parents[1] / "design" / "parts.json"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def differences(expected, actual):
    return {key: {"expected": expected.get(key), "actual": actual.get(key)}
            for key in sorted(set(expected) | set(actual))
            if key not in actual or key not in expected or expected[key] != actual[key]}


def bom(path):
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t" if "\t" in text.splitlines()[0] else ",")
    result = {}
    count = 0
    for row in reader:
        refs = [ref.strip() for ref in row["Designator"].split(",")]
        if int(row["Quantity"]) != len(refs):
            raise ValueError(f"{path}: quantity disagrees with {refs}")
        for ref in refs:
            if not ref or ref in result:
                raise ValueError(f"{path}: invalid or duplicated reference {ref!r}")
            result[ref] = {"value": row["Value"], "mpn": row["Manufacturer Part"],
                           "footprint": row["Footprint"]}
        count += 1
    return count, result


def netlist_pins(path, pcb=False):
    result = {}
    references = set()
    for comp in read_json(path)["components"].values():
        ref = comp["props"]["Designator"]
        if ref in references:
            raise ValueError(f"{path}: duplicate {ref}")
        references.add(ref)
        for pin, data in comp["pinInfoMap"].items():
            if data["number"] != pin:
                raise ValueError(f"{ref}.{pin}: inconsistent pin number")
            # The two unnumbered slide-switch alignment holes have no electrical net.
            if pcb and ref == "SW1" and pin == "" and data["net"] == "":
                continue
            result[f"{ref}.{pin}"] = data["net"]
    return result


def pcb_contents(path):
    records = {}
    doc_type = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        head, body = line.split("||", 1)
        header = json.loads(head)
        body = body.removesuffix("|")
        data = json.loads(body) if body else None
        if header["type"] == "DOCHEAD":
            doc_type = data["docType"]
        if doc_type == "PCB":
            key = (header["type"], header.get("id"))
            if data is None:
                records.pop(key, None)
            else:
                records[key] = (header, data)
    refs = {d["parentId"]: d["value"] for h, d in records.values()
            if h["type"] == "ATTR" and d["key"] == "Designator"}
    placement, geometry = {}, Counter()
    for h, d in records.values():
        kind = h["type"]
        if kind == "COMPONENT":
            ref = refs[h["id"]]
            if ref in placement:
                raise ValueError(f"{path}: duplicate component {ref}")
            placement[ref] = {key: d[key] for key in ("x", "y", "angle", "layerId")}
        elif kind in {"LINE", "VIA", "POLY", "ARC", "FILL", "POUR", "REGION", "PAD"}:
            shape = {k: v for k, v in d.items() if k not in
                     {"groupId", "partitionId", "zIndex", "locked", "specialColor", "id", "uuid"}}
            if kind == "LINE":
                a = (shape.pop("startX"), shape.pop("startY"))
                b = (shape.pop("endX"), shape.pop("endY"))
                shape["endpoints"] = sorted([a, b])
            if kind == "POLY" and d.get("polyType") == "BOARD_OUTLINE":
                kind = "BOARD_OUTLINE"
            # Primitive IDs and rendering order do not enter the geometry signature.
            geometry[kind, canonical(shape)] += 1
    return placement, geometry


def geometry_digest(geometry):
    return hashlib.sha256(canonical(sorted((k, obj, n) for (k, obj), n in geometry.items())).encode()).hexdigest()


def gerber(path):
    required_layers = ["Gerber_TopLayer.GTL", "Gerber_BottomLayer.GBL", "Gerber_BoardOutlineLayer.GKO",
                       "Gerber_TopSilkscreenLayer.GTO", "Gerber_TopSolderMaskLayer.GTS",
                       "Gerber_BottomSolderMaskLayer.GBS", "Gerber_TopPasteMaskLayer.GTP"]
    drill_files = ["Drill_PTH_Through.DRL", "Drill_NPTH_Through.DRL", "Drill_PTH_Through_Via.DRL"]
    with ZipFile(path) as archive:
        crc_error = archive.testzip()
        if crc_error:
            raise ValueError(f"CRC failed: {crc_error}")
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        files = {entry.filename: entry.file_size for entry in entries}
        if len(files) != len(entries) or any(n == 0 for n in files.values()):
            raise ValueError("Duplicate or empty ZIP entries")
        for layer in required_layers:
            data = archive.read(layer)
            if not (b"%FS" in data and data.rstrip().endswith(b"M02*") and re.search(rb"D0[13]\*", data)):
                raise ValueError(f"Gerber geometry or terminator missing in {layer}")
        for drill in drill_files:
            data = archive.read(drill)
            if not (b"M48" in data and data.rstrip().endswith(b"M30") and re.search(rb"(?m)^X[-\d.]+Y", data)):
                raise ValueError(f"Missing drill hits or end marker in {drill}")
    return {"zipCrcPassed": True, "members": files, "requiredArtwork": required_layers,
            "requiredDrillFiles": drill_files}


def verify(root, change=None):
    contract = read_json(DESIGN)
    if change is None:
        change = contract["v2"]
    parts = contract["parts"]
    pins = {f"{ref}.{pin}": net or "" for ref, part in parts.items() for pin, net in part["pins"].items()}
    if len(parts) != 21 or len(pins) != 60 or list(pins.values()).count("") != 2:
        raise ValueError("The design contract must have 21 parts, 58 connected pins and 2 NC pins")
    report = {"passed": False, "versions": {}, "errors": []}
    errors = report["errors"]
    boms, layouts, geometries = {}, {}, {}
    for version in ("v1", "v2"):
        directory = root / version
        result = report["versions"][version] = {}
        expected = {ref: {key: part[key] for key in ("value", "mpn", "footprint")}
                    for ref, part in parts.items()}
        if version == "v2":
            expected[change["ref"]].update(value=change["value"], mpn=change["mpn"])
        try:
            count, values = bom(directory / "BOM.csv")
            boms[version] = values
            result["bom"] = {"rows": count, "parts": len(values), "differences": differences(expected, values)}
            if result["bom"]["differences"]:
                errors.append(f"{version}: BOM contract mismatch")
            for key, filename in (("schematicPins", "netlist.json"), ("pcbPins", "pcb-netlist.json")):
                actual = netlist_pins(directory / filename, pcb=key == "pcbPins")
                result[key] = {"checked": len(actual), "connected": sum(bool(v) for v in actual.values()),
                               "noConnect": sorted(k for k, v in actual.items() if v == ""),
                               "differences": differences(pins, actual)}
                if result[key]["differences"]:
                    errors.append(f"{version}: {key} mismatch")
            checks = read_json(directory / "editor-checks.json")
            drc = checks["drc"]
            result["erc"] = checks["erc"]
            result["drc"] = drc
            if checks["erc"] != []:
                errors.append(f"{version}: ERC has findings")
            if (drc["state"] != "passed" or drc["totalCount"] != 0 or drc["failedItems"] != 0
                    or drc["violations"] or any(g["count"] != 0 for g in drc["groups"])):
                errors.append(f"{version}: DRC did not pass all rules")
            if len(checks["footprints"]) != len(parts):
                errors.append(f"{version}: editor footprint count differs from contract")
            editor_footprints = {f["ref"]: f["footprint"] for f in checks["footprints"]}
            result["editorFootprintDifferences"] = differences(
                {ref: part["footprint"] for ref, part in parts.items()}, editor_footprints)
            if result["editorFootprintDifferences"]:
                errors.append(f"{version}: editor footprint mismatch")
            board, = directory.rglob("*.epcb2")
            placement, geometry = pcb_contents(board)
            if set(placement) != set(parts):
                errors.append(f"{version}: native PCB instances differ from contract")
            layouts[version], geometries[version] = placement, geometry
            counts = Counter()
            for (kind, _), quantity in geometry.items():
                counts[kind] += quantity
            if not all(counts[k] for k in ("LINE", "VIA", "BOARD_OUTLINE")):
                errors.append(f"{version}: native geometry incomplete")
            result["geometry"] = {"components": len(placement), "primitiveCounts": dict(sorted(counts.items())),
                                  "sha256": geometry_digest(geometry)}
            result["gerber"] = gerber(directory / "Gerber.zip")
        except (OSError, KeyError, ValueError, TypeError, BadZipFile) as exc:
            errors.append(f"{version}: {exc}")
    if len(boms) == 2:
        report["bomChanges"] = differences(boms["v1"], boms["v2"])
        if set(report["bomChanges"]) != {change["ref"]}:
            errors.append("Expected exactly the timing resistor to change")
    if len(layouts) == 2:
        report["placementDifferences"] = differences(layouts["v1"], layouts["v2"])
        if report["placementDifferences"]:
            errors.append("Component coordinates, rotation or layer differ")
        before, after = geometries["v1"], geometries["v2"]
        def describe(delta):
            return [{"type": kind, "geometry": json.loads(shape), "count": count}
                    for (kind, shape), count in sorted(delta.items())]
        report["geometryDifferences"] = {"added": describe(after - before), "removed": describe(before - after)}
        if before != after:
            errors.append("Board routing, vias or outline differ")
    report["passed"] = not errors
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("native_root", type=Path, help="Contains the v1 and v2 export directories")
    root = cli.parse_args().native_root.resolve(strict=True)
    report = verify(root)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")
    Path(output.name).replace(root / "verification.json")
    print(("PASS" if report["passed"] else "FAIL"), root / "verification.json")
    for error in report["errors"]:
        print(error)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
