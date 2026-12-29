"""Scoped knowledge from the current saved objects, never from chat history."""
from collections import defaultdict
from hashlib import sha256
import json

from ..easyeda.board import split_record
from .checks import power, cc, PASS, UNKNOWN, FAIL, HRO, result
from .exports import read, unique, delivery
from .guide import SOURCES, VERSION
from .fabrication import mechanical
from .operating import BASE, operating, validate, power_fields
from .sheet import inspect_sheet
from .package_review import review_parts


def sheet_only(root, path, required):
    data = read(root, path, ".esch2")
    row = inspect_sheet(data, required)
    return dict(status="available", scope="sheet_only", layoutBlocked=row["state"] == FAIL, knowledgeVersion=VERSION,
                sheetSha256=row["sha256"], drawing=row, applied=False, fabricationApproved=False,
                nextAction=row["recheck"])


def libraries(data):
    devices, symbols, titles = {}, defaultdict(dict), {}
    active = symbol = None
    for number, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        head, body = split_record(line, number)
        meta = json.loads(head)
        if meta["type"] == "DOCHEAD":
            doc = json.loads(body)
            active = doc["uuid"] if doc["docType"] == "DEVICE" else None
            symbol = doc["uuid"] if doc["docType"] == "SYMBOL" else None
        elif symbol and meta["type"]=="META" and meta.get("id") == "META":
            titles[symbol] = json.loads(body).get("title") if body else None
        elif symbol and meta["type"] in ("ATTR","PIN"):
            key = meta["type"],meta.get("id")
            if body:
                symbols[symbol][key] = json.loads(body)
            else:
                symbols[symbol].pop(key,None)
        elif active and meta["type"] == "META" and meta.get("id") == "META":
            devices[active] = json.loads(body, object_pairs_hook=unique).get("attributes") or {} if body else {}
    return devices, symbols, titles


def names(records):
    fields = defaultdict(dict)
    for (kind,_), row in records.items():
        key, pin = row.get("key"), row.get("parentId")
        if kind=="ATTR" and key in ("Pin Number","Pin Name") and ("PIN",pin) in records:
            if key in fields[pin]:
                return {}
            fields[pin][key] = row.get("value")
    mapping = {str(v.get("Pin Number")):v.get("Pin Name") for v in fields.values()}
    return mapping if len(mapping)==len(fields) else {}


def saved_parts(board, objects, data, ambiguous=None):
    """Join designator, unique ID and device across documents. Nets come from PCB pads."""
    defaults, symbols, titles = libraries(data)
    fields = defaultdict(dict)
    duplicated = set()
    pcb_devices = defaultdict(list)
    for (kind, _), row in board.pcb.items():
        if kind == "ATTR" and row.get("key") == "Device":
            pcb_devices[row["parentId"]].append(row.get("value"))
    for (kind, _), row in objects.items():
        parent = row.get("parentId")
        if (kind == "ATTR" and ("COMPONENT", parent) in objects and row.get("key") in
                ("Designator", "Unique ID", "Device", "Manufacturer Part", "Supplier Part", "Tolerance", "Value", "Symbol", "Manufacturer", "Footprint")):
            key = row["key"]
            if key in fields[parent]:
                duplicated.add(parent)
            fields[parent][key] = None if key in fields[parent] else row.get("value")
    index = defaultdict(list)
    for parent, attrs in fields.items():
        attrs["_duplicate"] = parent in duplicated
        index[attrs.get("Designator")].append(attrs)
    parts, connectors = {}, []
    for ref, part in board.parts.items():
        attrs = index[ref][0] if len(index[ref]) == 1 else {}
        native = board.pcb["COMPONENT", part["id"]].get("attrs") or {}
        fp = board.footprints[part["footprint"]].get(("META", "META"), {}).get("title")
        pins = {}
        for _, number, net, _, _ in board.pad_primitives(part):
            if not number:
                continue
            if number in pins and ambiguous is not None:
                ambiguous.add(ref)
                continue
            if number in pins:
                raise ValueError("重复脚号，不能用唯一脚号追踪")
            pins[number] = net
        mpn = attrs.get("Manufacturer Part")
        if (mpn == HRO[0] or attrs.get("Supplier Part") == HRO[1] or fp == HRO[2]
                or {"A5", "B5"} <= pins.keys() and "USB" in str(fp).upper()):
            connectors.append(ref)
        device = native.get("DeviceName")
        try:
            device_info = json.loads(device) if isinstance(device, str) else {}
            uid = device_info.get("uuid")
        except (ValueError, AttributeError):
            uid, device_info = None, {}
        joined = bool(uid and uid == attrs.get("Device") and native.get("Unique ID")
                      and native["Unique ID"] == attrs.get("Unique ID"))
        inherited = defaults.get(uid, {}) if joined and not attrs.get("_duplicate") else {}
        if inherited.get("Footprint") != part["footprint"]:
            inherited = {}
        table_identity = tuple(attrs.get(k) if attrs.get(k) is not None else inherited.get(k)
                               for k in ("Manufacturer Part", "Supplier Part")) + (fp,)
        symbol = attrs.get("Symbol") or inherited.get("Symbol")
        matched = (bool(inherited) and symbol == inherited.get("Symbol")
                   and all(table_identity) and table_identity[:2] ==
                   (inherited.get("Manufacturer Part"),inherited.get("Supplier Part"))
                   and attrs.get("Manufacturer") in (None, inherited.get("Manufacturer")))
        parts[ref] = dict(verified=table_identity if matched else (), maker=inherited.get("Manufacturer"),
                          names=names(symbols.get(symbol,{})),symbolTitle=titles.get(symbol),
                          tableIdentity=table_identity if joined else (), identity=(mpn, attrs.get("Supplier Part"), fp) if joined else (),
                          pins=pins, value=attrs.get("Value"), tolerance=attrs.get("Tolerance"))
        # Keep the legacy identity checks separate from the extra ST evidence.
        pcb_library = board.devices.get(uid, {})
        candidates = (mpn, device_info.get("name"), defaults.get(uid, {}).get("Manufacturer Part"),
                      pcb_library.get("Manufacturer Part"), titles.get(symbol))
        if any(str(name).upper().startswith("LD1117") for name in candidates):
            keys = ("Manufacturer", "Manufacturer Part", "Supplier Part", "Footprint", "Symbol")
            aligned = (matched and pcb_devices[part["id"]] == [uid]
                       and attrs.get("Footprint") in (None, part["footprint"])
                       and board.pcb["COMPONENT", part["id"]].get("pinSwap") is False
                       and all(inherited.get(k) == pcb_library.get(k) for k in keys)
                       and titles.get(symbol) == device_info.get("name") == table_identity[0])
            parts[ref].update(ld1117=True, libraryAligned=aligned)
    return parts, connectors


def budget(root, path):
    data = {}
    if path is not None:
        raw = read(root, path, ".json", 32768)
        data = json.loads(raw, object_pairs_hook=unique)
        validate(data)
    row = power(dict({k:v for k,v in data.items() if k in BASE}, continuous=True, topology="pass-through+LDO",
                     sourceKind="specified-budget" if path is not None else None))
    row.update(scope="仅在直通 5 V 与线性 3.3 V 同时外载假设下试算，未确认用户承诺和真实源能力",
               sourceAuthenticated=False, caseSha256=sha256(raw).hexdigest() if path is not None else None)
    return row, data


def review(root, board, objects, data, plan, parameters, folder, required, role, case, shield=None):
    rows, conflicts = [], []
    ambiguous = set()
    package_parts = {}
    try:
        parts, connectors = saved_parts(board, objects, data, ambiguous)
        package_parts = parts
        if ambiguous:
            # Keep legacy board-wide checks fail-closed. Only independent package
            # observations may survive duplicate pad labels on another device.
            for ref in ambiguous:
                package_parts[ref]["libraryAligned"] = False
            raise ValueError("ambiguous pad numbers")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        parts, connectors = {}, []
        conflicts.append("器件属性或脚号无法唯一映射")
    mapping_conflicts = len(conflicts) if package_parts and ambiguous else 0
    power_row, conditions = budget(root, case)
    if connectors or case is not None:
        rows.append(power_row)
    for ref in connectors:
        row = cc(parts, ref, role or "sink-discrete-no-detect")
        row["role"] = role or "待确认，按无识别分立受电预查"
        if role is None and row["state"] in (PASS, FAIL):
            row["conditional"] = row["state"]
            row["state"] = UNKNOWN
            row["missing"].append("确认受电角色及控制器方案")
        if parameters.get("status") == "conflict":
            if row["state"] == PASS:
                row["state"] = UNKNOWN
            row.pop("conditional", None)
            row["missing"].append("先消除资料冲突")
        if isinstance(row["facts"], list) and any("冲突" in item["reason"] for item in row["facts"]):
            conflicts.append(f"{ref} 下拉料号、阻值或容差待核实")
        rows.append(row)
    if not connectors:
        rows.append(result("02", "插座", UNKNOWN, "无已识别的 USB-C 插座", ["型号与封装"],
                           "未判定受电接线", "核对接口角色和器件原厂图"))
    if parameters.get("status") == "conflict":
        conflicts.append("指定资料与保存值冲突，见 parameterEvidence")
    binding, render, layers, art = dict(status="not_provided"), None, [], None
    if folder is not None:
        try:
            binding, render, layers, art = delivery(root, folder, plan, board, parts, shield)
            if binding.get("reason"):
                conflicts.append("交付核验失败 " + binding.get("checking", folder) + " " + binding["reason"])
            if binding.get("invalid"):
                conflicts.append("以下文件缺失或与清单不符：" + "、".join(binding["invalid"]))
        except Exception as exc:
            # Third-party decoders may fail on unsupported artwork. Never publish partial approval.
            binding = dict(status="unverified", reason=str(exc)[:160] if type(exc) is ValueError else type(exc).__name__)
            conflicts.append("交付版本、格式或图层未能核实")
    drawing = inspect_sheet(data, required, render)
    rows.append(drawing)
    for ref in connectors:
        identity = parts[ref]["identity"] if parameters.get("status") != "conflict" else ()
        rows.append(mechanical(board, ref, identity, art if folder is None or art else {}))
    present = {row["rule"] for row in layers}
    if "09" not in present:
        layers.append(result("09", "固定铜面过孔", UNKNOWN, [], ["同版双层铜、板框与孔表"],
                             "回流或跨层连接待核", "重导制造层，不能据此删孔"))
    if "TABLE" not in present:
        layers.append(result("TABLE", "BOM 与位置表", UNKNOWN, [], ["同版 CSV 与 XLSX"],
                             "装配待核", "逐项核对交付目录与保存版"))
    if "08" not in present:
        layers.append(result("08", "制造层", UNKNOWN, [], ["同版 Gerber 丝印与开窗"],
                             "可能裁字", "在指定交付目录核对清单与同侧导出物"))
    rows.extend(layers)
    rows.extend(operating(board,parts,conditions,power_row,art,
                          any(r["rule"]=="09" and r.get("pairs") for r in layers),
                          parameters.get("status")=="conflict"))
    for row in rows:
        row["basis"] = SOURCES[row["rule"]]
        row["risk"] = {"01": "供电", "02": "接口", "03":"压差", "04":"结温", "05":"稳定性", "06":"接口与指示", "07": "可读性", "08": "制造", "09": "回流", "MECH": "插合", "TABLE": "装配", "PASTE": "钢网", "DRILL": "重复钻孔"}[row["rule"]]
        row["riskLevel"] = {"01": "高", "02": "高", "03":"高", "04":"高", "05":"高", "06":"高", "07": "低", "08": "中", "09": "中", "MECH": "中", "TABLE": "高", "PASTE": "高", "DRILL": "高"}[row["rule"]]
    blocked = (parameters.get("status") not in ("not_provided", "compared") or bool(conflicts[mapping_conflicts:])
               or (mapping_conflicts and folder is not None)
               or any(row["rule"] == "TABLE" and row["state"] == FAIL for row in layers))
    rows.extend(review_parts(package_parts, blocked, conditions.get("regulator", {})))
    power_input = dict(status="not_provided" if case is None else "partial" if BASE-conditions.keys() else "provided",
                       **power_fields(conditions), path=case,
                       nextAction="将确认值写入工作区 JSON，以 power_case 传相对路径。稳压器参数放 regulator 对象，未知项省略。provided 只表示基础字段已传。")
    return dict(version=VERSION, checks=rows, conflicts=conflicts, delivery=binding, powerInput=power_input,
                sheetSha256=sha256(data).hexdigest(), pcbSha256=board.digest,
                requirements=dict(operatingCase=conditions, chineseFrames=True if required is None else required, usbRole=role, shieldStitching=shield), measured=False,
                projectSha256=plan["projectSha256"],
                sourceAuthenticated=False, scope="按保存版与指定工况分项检查，不能据此批准制造",
                unresolved=[dict(rule=r["rule"], target=r["target"], state=r["state"], recheck=r["recheck"])
                            for r in rows if r["state"] in (UNKNOWN, FAIL)])
