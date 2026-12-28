"""M13.5 local research prompts. No catalogue search, network access or release decisions."""
from hashlib import sha256
import json
import re

from .checks import UNKNOWN, result

VERSION = "M13.5"
RULE = "M13-PKG-001"
REVISION = 1
DOCUMENT = "ST DocID2572 Rev 38"
PDF = "4fd8415a20d932fdc1de5be99e1aa5d2af1546f05c0a785a047ff93420364348"
BASIS = DOCUMENT + "，p.44 表26，p.6 图2，p.8 图4，p.7 表2，p.12 表6。仅作核对提示。"
# Independently verified against the M13.3 audit. No fuzzy footprint conversion.
CODES = {
    "LD1117V33": ("TO-220", ("GND", "OUT", "IN"), "OUT", 50, 5),
    "LD1117D33TR": ("SO-8", ("GND", "OUT", "OUT", "IN", "NC", "OUT", "OUT", "NC"), None, 55, 20),
    "LD1117DT33TR": ("DPAK", ("GND", "OUT", "IN"), "OUT", 100, 8),
}
CAD = {"LD1117V33": ("TO-220-3_L10.0-W4.5-P2.54-L", "C283467")}
PINNED = "c4e71d6cea0b1d0ad41a43ade2ef10e6b5a4872043bda12ea2e31b6b7154ec87"
TOPICS = {
    "identity": r"选型|封装|型号|料号|BOM|替代|package|footprint|订货",
    "pins": r"脚|引线|针序|接线|网络|接地|输出|pin|VOUT|VIN|NC|TAB|绝缘|散热片",
    "thermal": r"散热|发热|热阻|温升|结温|损耗|电流|负载|带载|thermal|[θR]th|JA|JC",
}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def fingerprint():
    return sha256(encoded([RULE, REVISION, DOCUMENT, PDF, CODES, CAD])).hexdigest()


def trace(reason, payload):
    return dict(version=VERSION, rule=RULE, revision=REVISION, reason=reason,
                contextBytes=len(encoded(payload)), researchOnly=True)


def package(mpn, footprint):
    return mpn in CODES and (footprint == CODES[mpn][0] or
                             mpn in CAD and footprint == CAD[mpn][0])


def reference(mpn):
    code, pins, tab, ja, jc = CODES[mpn]
    return dict(package=code, pins={str(i): v for i, v in enumerate(pins, 1)}, tab=tab,
                thetaJA_C_W=ja, thetaJC_C_W=jc, pdfSha256=PDF)


def guide(stage, task, role, mpn, footprint):
    """None delegates unrelated queries to the existing general knowledge lookup."""
    def miss(reason):
        return dict(version=VERSION, matched=False, questions=[], retrieval=trace(reason, []),
                    next="未核实。请按 ST 完整订货号、封装和原厂版次核对，不能借用近名型号。")

    task = task or ""
    if not str(mpn).upper().startswith("LD1117") and "LD1117" not in task.upper():
        return None
    if stage in ("cli", "routing") or role not in (None, "power"):
        return miss("stage_or_role")
    if fingerprint() != PINNED:
        return miss("revision_changed")
    if mpn not in CODES:
        return miss("exact_mpn_required")
    # Free text can veto a match, but never supplies a missing structured MPN.
    mentioned = re.findall(r"(?i)(?:[a-z0-9]*1117|TLV755|(?<![a-z0-9])(?:DT?33TR|V33))[a-z0-9_.-]*", task)
    if any(model.rstrip(".") != mpn for model in mentioned):
        return miss("ambiguous_model")
    package_hints = re.findall(r"(?i)(?:TO-?\d+|SO(?:IC)?-?\d+|D2?PAK|SOT-?\d+|DBV|DRV)[a-z0-9_.-]*", task)
    if any(not package(mpn, hint.rstrip(".").upper()) for hint in package_hints):
        return miss("ambiguous_package")
    if footprint is not None and not package(mpn, footprint):
        return miss("footprint_mismatch")
    code = CODES[mpn][0]
    questions = {
        "identity": f"请按 ST 订货号 {mpn} 核对 {code} 与实际库封装，是否有同版 BOM 和器件库记录？",
        "pins": ("请逐脚核对四个输出的预期网络与两处 NC 的处理，有顶视映射吗？" if code == "SO-8" else
                 "请按顶视核对三脚和输出端金属 TAB，散热片与机壳之间如何绝缘？"),
        "thermal": "最高输入、连续负载和环境温度是多少？分清 JA 与 JC，不能把 950 mA 典型值当持续额定值。",
    }
    topics = [k for k, pattern in TOPICS.items() if not task or task == mpn or re.search(pattern, task, re.I)]
    if not topics:
        return miss("topic_mismatch")
    if footprint is None and "identity" not in topics:
        topics.insert(0, "identity")
    rows = [dict(rule=RULE, model=mpn, question=questions[k], topic=k, basis=BASIS) for k in topics[:3]]
    rows[0]["packageEvidence"] = reference(mpn)
    reason = "exact_mpn_footprint" if footprint else "exact_mpn_confirm_footprint"
    return dict(version=VERSION, matched=True, questions=rows, retrieval=trace(reason, rows),
                next="仅为 ST 固定 3.3 V 版查表提示，尚未核实实际器件、装配和热路径。")


def inspect_pins(part, spec):
    pins, expected = part["pins"], spec["pins"]
    findings = []
    if part["names"].keys() != expected.keys():
        findings.append("符号脚号集合与原厂数字脚不一致")
    if pins.keys() != expected.keys():
        findings.append("焊盘脚号集合与原厂数字脚不一致，另查 TAB 映射")
    for n, role in expected.items():
        actual = part["names"].get(n)
        valid = (role, "V" + role) if role in ("IN", "OUT") else (role,)
        if actual not in valid:
            findings.append(f"{n} 脚符号名称待核，预期 {role}")
        if role == "NC":
            if pins.get(n) != "":
                findings.append(f"{n} 脚 NC 未确认悬空，查允许条件")
        elif not pins.get(n):
            findings.append(f"{n} 脚 {role} 缺少网络")
    outputs = [pins.get(n) for n, role in expected.items() if role == "OUT"]
    if len(set(filter(None, outputs))) > 1:
        findings.append("多个 OUT 网络不同，逐脚核对项目同网约定")
    rails = {pins.get(n) for n, role in expected.items() if role in ("GND", "IN")}
    if None not in rails and "" not in rails and (len(rails) != 2 or rails.intersection(outputs)):
        findings.append("输入、输出和地未见三个独立网络")
    return findings


def oversized(ref):
    row = result(RULE, ref, UNKNOWN, {}, ["脚号或网络记录超出本试点范围"],
                 "封装身份待核", "按位号核对库记录与实际脚号", basis="未采用封装表", risk="封装与热路径", riskLevel="高")
    row["retrieval"] = trace("pin_scope_exceeded", row)
    return row


def review_parts(parts, blocked, regulator):
    for ref, part in sorted(parts.items()):
        if not part.get("ld1117"):
            continue
        identity = part["verified"]
        facts, missing = {}, []
        if blocked:
            reason = "evidence_conflict"
            missing.append("先核对指定资料、交付物与工程版本，解除冲突后重查")
        elif fingerprint() != PINNED:
            reason = "revision_changed"
            missing.append("规则或原厂资料换版，需重新取证")
        elif not identity or not part["libraryAligned"] or part["maker"] not in (
                "ST", "STMicroelectronics", "ST(意法半导体)"):
            reason = "identity_unverified"
            missing.append("核对 ST 厂商、实例属性、器件库、换脚状态及封装引用")
        elif identity[0] not in CODES:
            reason = "exact_mpn_required"
            missing.append("查完整订货号，未覆盖该后缀或变体")
        elif not package(identity[0], identity[2]) or (
                identity[0] in CAD and identity[1] != CAD[identity[0]][1]):
            reason = "footprint_or_supplier_mismatch"
            missing.append("封装或商城编号未匹配，核对同版 BOM 与实体焊盘")
        else:
            reason = "saved_device_and_footprint"
            spec = reference(identity[0])
            if (len(part["pins"]) > 8 or len(part["names"]) > 8
                    or any(len(str(s)) > 128 for mapping in (part["pins"], part["names"])
                           for item in mapping.items() for s in item)):
                yield oversized(ref)
                continue
            facts = dict(model=identity[0], footprint=identity[2], supplier=identity[1],
                         observedPins=part["pins"], symbol=part["names"], packageEvidence=spec)
            missing.extend(inspect_pins(part, spec))
            if spec["tab"]:
                missing.append("器件 TAB 内接输出，另核散热片、螺钉和机壳的接触与绝缘")
            if regulator.get("ref") == ref and regulator.get("thetaSource") == "datasheet":
                stated = regulator.get("thetaJA_C_W")
                if stated != spec["thetaJA_C_W"]:
                    missing.append("工况声明的手册 JA 缺失或与该封装表值不符，核查列和单位")
            missing.append("需独立预期网络、同版 BOM、实际负载和热路径，不能据网名推断电压")
        row = result(RULE, ref, UNKNOWN, facts, missing, "换封装可能错接或误估温升",
                     "按完整订货号核对顶视图、焊盘和热参数，保存后重新绑定",
                     basis=BASIS if facts else "未采用封装表，证据不足或冲突", risk="封装与热路径", riskLevel="高")
        row["retrieval"] = trace(reason, row)
        yield row
