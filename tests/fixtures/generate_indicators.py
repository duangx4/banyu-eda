"""Deterministic synthetic dual-indicator board for saved-format tests."""
import argparse
import json
from pathlib import Path

TITLE = "Indicators"
BOARD_ID = "m11-board"
PCB_ID = "m11-pcb"
SCHEMATIC_ID = "m11-schematic"
SHEET_ID = "m11-sheet"

# Pin offsets are native mil coordinates relative to the instance.
FOOTPRINTS = {
    "fixture-connector": [(0, 0), (0, 160), (0, 320)],
    "fixture-resistor": [(-20, 0), (20, 0)],
    "fixture-led": [(-20, 0), (20, 0)],
}
PARTS = {
    "J1": ("fixture-connector", (80, 80), ("5V_IN", "3V3_IN", "GND"), "Power input"),
    "R1": ("fixture-resistor", (200, 80), ("5V_IN", "LED_5V_A"), "1 kΩ"),
    "D1": ("fixture-led", (360, 80), ("LED_5V_A", "GND"), "Fixture amber LED"),
    "R2": ("fixture-resistor", (200, 240), ("3V3_IN", "LED_3V3_A"), "680 Ω"),
    "D2": ("fixture-led", (360, 240), ("LED_3V3_A", "GND"), "Fixture green LED"),
}
TRACES = (
    ("trace-5v-feed", "5V_IN", (80, 80), (180, 80), 6, False),
    ("trace-3v3-feed", "3V3_IN", (80, 240), (180, 240), 6, False),
    ("trace-5v-anode", "LED_5V_A", (220, 80), (340, 80), 8, False),
    ("trace-3v3-anode", "LED_3V3_A", (220, 240), (340, 240), 8, False),
    ("trace-return-upper", "GND", (380, 80), (380, 240), 8, False),
    ("trace-return-lower", "GND", (380, 240), (380, 400), 8, False),
    ("trace-return-locked", "GND", (380, 400), (80, 400), 8, True),
)
# Each output is generated directly from the same baseline.
WIDEN = {
    "baseline": None,
    "widen-5v": "trace-5v-feed",
    "widen-3v3": "trace-3v3-feed",
    "wrong-5v": "trace-3v3-feed",
    "wrong-3v3": "trace-5v-feed",
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class DocumentLog:
    def __init__(self):
        self.rows = []

    def add(self, kind, record_id=None, **fields):
        header = dict(type=kind, ticket=len(self.rows) + 1)
        if record_id is not None:
            header["id"] = record_id
        self.rows.append(f"{encode(header)}||{encode(fields)}|\n")

    def write(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes("".join(self.rows).encode("utf-8"))


def write_pcb(path, widened):
    log = DocumentLog()
    for footprint, offsets in FOOTPRINTS.items():
        log.add("DOCHEAD", docType="FOOTPRINT", uuid=footprint)
        log.add("META", "META", title=footprint)
        low, high = min(x for x, _ in offsets) - 12, max(x for x, _ in offsets) + 12
        bottom = max(y for _, y in offsets) + 12
        log.add("POLY", "body", layerId=48,
                path=[low, -12, "L", high, -12, high, bottom, low, bottom, low, -12])
        for pin, (x, y) in enumerate(offsets, 1):
            log.add("PAD", f"pad-{pin}", centerX=x, centerY=y, num=str(pin), layerId=1, padAngle=0,
                    defaultPad=dict(padType="RECT", width=18, height=18))

    log.add("DOCHEAD", docType="PCB", uuid=PCB_ID)
    log.add("META", "META", title=TITLE)
    for layer, role, name in ((1, "TOP", "Top Layer"), (2, "BOTTOM", "Bottom Layer"), (11, "BOARDOUTLINE", "Board Outline")):
        log.add("LAYER", encode(["LAYER", layer]), layerType=role, layerName=name, use=True, locked=False)
    log.add("POLY", "board-outline", layerId=11,
            path=[0, 0, "L", 450, 0, 450, 460, 0, 460, 0, 0])
    log.add("RULE", encode(["RULE", "TRACK", "Synthetic default"]), ruleState="DEFAULT",
            ruleContext=dict(unit="mm", track=dict(isOpen=True, content=[
                dict(layerId=1, stroMin=5, stroDef=6, stroMax=20)])))
    for net in sorted({net for _, _, nets, _ in PARTS.values() for net in nets}):
        log.add("NET", encode(["NET", net]), netName=net)
    for ref, (footprint, (x, y), nets, value) in PARTS.items():
        instance = f"pcb-{ref}"
        log.add("COMPONENT", instance, layerId=1, locked=ref == "J1", x=x, y=y, angle=0)
        for key, item in (("Designator", ref), ("Footprint", footprint), ("Value", value)):
            log.add("ATTR", f"{instance}-{key}", parentId=instance, key=key, value=item)
        for pin, net in enumerate(nets, 1):
            log.add("PAD_NET", encode(["PAD_NET", instance, str(pin), f"pad-{pin}"]), padNet=net)
    for record_id, net, (x1, y1), (x2, y2), width, locked in TRACES:
        log.add("LINE", record_id, startX=x1, startY=y1, endX=x2, endY=y2,
                width=10 if record_id == widened else width, netName=net, layerId=1, locked=locked)
    log.write(path)


def write_sheet(path):
    log = DocumentLog()
    for footprint, offsets in FOOTPRINTS.items():
        symbol = f"symbol-{footprint}"
        log.add("DOCHEAD", docType="SYMBOL", uuid=symbol)
        log.add("META", "META", title=symbol)
        log.add("PART", f"{symbol}.1", title=f"{symbol}.1")
        for pin, (x, y) in enumerate(offsets, 1):
            pin_id = f"pin-{pin}"
            log.add("PIN", pin_id, partId=f"{symbol}.1", x=x, y=-y, length=10,
                    rotation=0 if x <= 0 else 180, yAxisDirection="up")
            log.add("ATTR", f"{pin_id}-number", parentId=pin_id, key="Pin Number", value=str(pin))

    log.add("DOCHEAD", docType="SCH_PAGE", uuid=SHEET_ID)
    log.add("META", "META", title=TITLE, schematic=SCHEMATIC_ID)
    log.add("CANVAS", "CANVAS", originX=0, originY=0, yAxisDirection="up")
    for ref, (footprint, (x, y), _, value) in PARTS.items():
        symbol = f"symbol-{footprint}"
        instance = f"sch-{ref}"
        log.add("COMPONENT", instance, partId=f"{symbol}.1", x=x, y=-y,
                rotation=0, isMirror=False, yAxisDirection="up")
        for key, item in (("Designator", ref), ("Symbol", symbol), ("Footprint", footprint), ("Value", value)):
            log.add("ATTR", f"{instance}-{key}", parentId=instance, key=key, value=item)
    for record_id, net, (x1, y1), (x2, y2), _, _ in TRACES:
        wire = f"wire-{record_id}"
        log.add("WIRE", wire, locked=False)
        log.add("LINE", f"segment-{record_id}", lineGroup=wire,
                startX=x1, startY=-y1, endX=x2, endY=-y2, yAxisDirection="up")
        log.add("ATTR", f"net-{record_id}", parentId=wire, key="NET", value=net)
    log.write(path)


def write_project(root, widened):
    root.mkdir(parents=True)
    profile = dict(
        boards={BOARD_ID: dict(uuid=BOARD_ID)},
        pcbs={PCB_ID: dict(uuid=PCB_ID, title=TITLE, board=BOARD_ID)},
        schematics={SCHEMATIC_ID: dict(uuid=SCHEMATIC_ID, name="Main", board=BOARD_ID)},
        sheets={SHEET_ID: dict(uuid=SHEET_ID, schematic_uuid=SCHEMATIC_ID, title=TITLE)},
    )
    project = root / f"{TITLE}.eprj3"
    project.write_bytes((json.dumps(dict(name=TITLE, format="folder", profile=profile), indent=2) + "\n").encode())
    write_pcb(root / "pcb" / f"{TITLE}.epcb2", widened)
    write_sheet(root / "sch" / "Main" / f"{TITLE}.esch2")
    return project


def generate(output):
    output = Path(output)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"需要空输出目录：{output}")
    return {name: write_project(output / name, target) for name, target in WIDEN.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new or empty output directory")
    args = parser.parse_args()
    for project in generate(args.output).values():
        print(project)
