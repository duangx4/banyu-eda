"""Format the Breathe sheet with functional frames and readable annotations."""
import json


FUNCTIONAL_BLOCKS = (
    ("usb-charge", 65, -60, 635, -335),
    ("battery-mode", 655, -60, 1105, -335),
    ("oscillator", 65, -342, 565, -650),
    ("led-driver", 575, -342, 1105, -650),
)
HEADINGS = {
    "USB-C input and 50 mA Li-ion charger": ("USB-C 输入与锂电池充电", 80, -80),
    "Protected 1S Li-ion cell / mode selector": ("电池接口与充电 / 运行切换", 670, -80),
    "CMOS 555 oscillator": ("555 振荡与呼吸周期", 80, -358),
    "LED current envelope": ("亮度包络与 LED 恒流驱动", 605, -358),
}
NOTES = {
    "Pin 1 = BAT+     Pin 2 = GND": "J2 接带保护的单节锂电池，1 脚 BAT+，2 脚 GND",
    "CHARGE connects BAT to CHG_BAT. RUN connects BAT to VLED.": "SW1 充电档接 CHG_BAT，运行档接 VLED",
    "Timing follows 2 ln(2) x R4 x C3.": "呼吸周期 T ≈ 2 ln(2) × R4 × C3",
    "LED current follows ENV / R7.": "LED 电流 I ≈ ENV / R7",
}


def format_breathe_schematic(path):
    """Change drawing primitives only, retaining component and wire geometry."""
    lines = path.read_bytes().splitlines(keepends=True)
    output = []
    doc_type = None
    last_ticket = 0
    labels = 0
    for line in lines:
        if not line.strip():
            output.append(line)
            continue
        header, raw = line.rstrip(b"\r\n").removesuffix(b"|").split(b"||", 1)
        meta = json.loads(header)
        body = json.loads(raw) if raw else {}
        kind = meta["type"]
        if kind == "DOCHEAD":
            doc_type = body["docType"]
        if doc_type != "SCH_PAGE":
            output.append(line)
            continue
        last_ticket = max(last_ticket, meta["ticket"])
        if str(meta.get("id", "")).startswith("banyu-frame-"):
            continue
        changed = False
        if kind == "ATTR" and body["key"] in {"Designator", "Value"} and body.get("valueVisible"):
            body.update(fontSize=7.5, color="#005080")
            labels += 1
            changed = True
        if kind == "TEXT":
            text = body["value"]
            if text in HEADINGS:
                title, x, y = HEADINGS[text]
                body.update(value=title, x=x, y=y, fontSize=11, fontWeight=True,
                            color="#7b21b5", fontFamily="Microsoft YaHei")
                changed = True
            elif text in NOTES:
                body.update(value=NOTES[text], fontSize=7.5, color="#333333",
                            fontFamily="Microsoft YaHei")
                if text.startswith("Timing follows"):
                    body.update(x=80, y=-639)
                elif text.startswith("LED current"):
                    body.update(x=605, y=-639)
                changed = True
        if changed:
            line = header + b"||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"|\n"
        output.append(line if line.endswith((b"\r", b"\n")) else line + b"\n")
    if doc_type != "SCH_PAGE":
        raise ValueError("Expected the Breathe schematic page at the end of the native document")
    for index, (name, left, top, right, bottom) in enumerate(FUNCTIONAL_BLOCKS, start=1):
        meta = {"type": "RECT", "ticket": last_ticket + index, "id": "banyu-frame-" + name}
        body = {"partId": "", "groupId": "", "locked": False, "zIndex": -1,
                "dotX1": left, "dotY1": top, "dotX2": right, "dotY2": bottom,
                "radiusX": 6, "radiusY": 6, "rotation": 0, "strokeColor": "#555555",
                "strokeWidth": 1, "strokeStyle": "SHORT_DASH", "fillColor": None,
                "fillStyle": "NONE", "yAxisDirection": "up"}
        output.append((json.dumps(meta, separators=(",", ":")) + "||" +
                       json.dumps(body, separators=(",", ":")) + "|\n").encode("utf-8"))
    path.write_bytes(b"".join(output))
    return {"functionalBlocks": len(FUNCTIONAL_BLOCKS), "componentLabels": labels}
