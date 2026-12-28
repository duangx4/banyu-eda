"""M12 offline checks. Inputs are observations, never caller-supplied verdicts."""
from decimal import Decimal
import math

PASS, FAIL, UNKNOWN, NA = "符合", "不符合", "未核实", "不适用"
HRO = ("TYPE-C-31-M-12", "C165948", "USB-C_SMD-TYPE-C-31-M-12_1")
RD = ("0603WAF5101T5E", "C23186", "R0603")


def result(rule, target, state, facts, missing, impact, action, **details):
    return dict(rule=rule, target=target, state=state, facts=facts, missing=missing,
                impact=impact, recheck=action, **details)


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def power(data):
    """A conditional budget is not a measured board rating."""
    def report(state, facts, missing, **details):
        return result("01", "持续输出的输入预算约束", state, facts, missing,
                      "电压跌落、保护动作或过热", "核实源端限制，在输入和环境边界同时加载，测两路电压及稳态温升",
                      boardRating=NA if state == NA else UNKNOWN, **details)

    if data.get("continuous") is False:
        return report(NA, "未承诺持续输出", [])
    if data.get("continuous") is not True or data.get("topology") != "pass-through+LDO":
        return report(UNKNOWN, "不能套用直通加线性稳压模型", ["持续负载目标及供电拓扑"])
    limits = ("rail5_mA", "rail3_mA", "internalMax_mA", "sourceMin_mA")
    missing = [k for k in limits if not number(data.get(k)) or data[k] < 0]
    if data.get("sourceKind") != "specified-budget":
        missing.append("供电来源及同工况可用电流依据")
    if data.get("simultaneous") is not True:
        missing.append("两路同时外载")
    if not all(number(data.get(k)) for k in ("vinMin_V", "vinMax_V")) or not (
            0 < data["vinMin_V"] <= data["vinMax_V"]):
        missing.append("板端输入电压范围")
    if not number(data.get("ambientMax_C")) or data["ambientMax_C"] < -273.15:
        missing.append("最高环境温度")
    pending = ["实际源端限流复核", "最小压差及散热条件", "稳态温升与输出实测"]
    if missing:
        return report(UNKNOWN, "器件额定值、保持电流或自制表格不足以证明板级能力",
                      missing + pending, budget=UNKNOWN)
    a, b, internal, supply = (Decimal(str(data[k])) for k in limits)
    demand = a + b + internal
    margin = supply - demand
    return report(FAIL if margin < 0 else UNKNOWN,
                  f"给定工况输入预算 {supply} mA，需求上界 {demand} mA，余量 {margin} mA",
                  pending, budget=FAIL if margin < 0 else PASS,
                  margin_mA=float(margin), demand_mA=float(demand))


def parts(netlist):
    """Normalize an EasyEDA exported netlist, retaining explicit NC pins."""
    out = {}
    for item in netlist["components"].values():
        p = item["props"]
        ref = p["Designator"]
        pins = {k: t["net"] for k, t in item["pinInfoMap"].items()}
        if not ref or ref in out or not pins or any(not isinstance(n, str) for n in pins.values()):
            raise ValueError("网表位号或引脚异常")
        out[ref] = dict(identity=tuple(p.get(k) for k in ("Manufacturer Part", "Supplier Part", "FootprintName")),
                        pins=pins, value=p.get("Value"), tolerance=p.get("Tolerance"))
    return out


def pinmap(board):
    return {f"{ref}.{pin}": net for ref, part in board.items() for pin, net in part["pins"].items()}


def cc(board, ref, role):
    """Inspect each CC pin in the complete, single-sink discrete topology."""
    def report(state, facts, missing, **details):
        return result("02", ref, state, facts, missing, "可能仅单向上电或无法被识别",
                      "重读 A5、B5 各自到地的完整网络，核总等效阻值并双向插入测试", **details)

    if role == "source":
        return report(NA, "供电端", [])
    if role != "sink-discrete-no-detect":
        return report(UNKNOWN, "未确认纯分立无识别方案", ["控制器规格、角色及内部终端"])
    jack = board.get(ref, {})
    if jack.get("identity") != HRO:
        return report(UNKNOWN, "未匹配已核插座和封装", ["原厂针序与封装映射"])
    pins = jack.get("pins", {})
    if not all(isinstance(p.get("pins"), dict) and p["pins"] for p in board.values()):
        return report(UNKNOWN, "器件引脚记录不完整", ["完整网表"])
    if any(not pins.get(k) for k in ("A4B9", "B4A9")):
        return report(UNKNOWN, "未取得 VBUS 网络", ["电源基准"])
    if any(pins.get(k) != "GND" for k in ("A1B12", "B1A12")):
        return report(UNKNOWN, "插座回流基准不明", ["地网络"])
    rows = []
    for pin, other in (("A5", "B5"), ("B5", "A5")):
        net = pins.get(pin)
        row = dict(pin=f"{ref}.{pin}", net=net)
        rows.append(row)
        if net is None:
            row.update(state=UNKNOWN, reason="缺脚记录")
            continue
        if not net:
            row.update(state=FAIL, reason="明确悬空")
            continue
        if net == pins.get(other):
            row.update(state=FAIL, reason="CC1 与 CC2 并接")
            continue
        if net in {"GND", pins.get("A4B9"), pins.get("B4A9")}:
            row.update(state=FAIL, reason="直连电源或地")
            continue
        peers = [(r, k) for r, part in board.items() for k, n in part["pins"].items()
                 if n == net and (r, k) != (ref, pin)]
        row["peers"] = [f"{r}.{k}" for r, k in peers]
        if not peers:
            row.update(state=FAIL, reason="无下拉支路")
            continue
        if len(peers) != 1:
            row.update(state=UNKNOWN, reason="有附加支路，核总等效")
            continue
        r, k = peers[0]
        part = board[r]
        if part.get("identity") != RD or set(part["pins"]) != {"1", "2"}:
            row.update(state=UNKNOWN, reason="待核下拉器件或控制器")
        elif part["pins"]["2" if k == "1" else "1"] != "GND":
            row.update(state=FAIL, reason="下拉另一端未接地")
        elif (part.get("value"), part.get("tolerance")) != ("5.1kΩ", "±1%"):
            row.update(state=UNKNOWN, reason="阻值、容差与料号缺失或冲突")
        else:
            row.update(state=PASS, reason="独立分立 Rd，初始 5049–5151 Ω")
    states = [row["state"] for row in rows]
    state = FAIL if FAIL in states else UNKNOWN if UNKNOWN in states else PASS
    return report(state, rows, [row["pin"] for row in rows if row["state"] == UNKNOWN],
                  scope="仅网表拓扑与标称初始容差")


def drawing(required, page, frames, before=None, after=None):
    """Reject structural counterexamples. Rendered semantics remain a separate review."""
    errors, gaps = [], []
    if before is not None or after is not None:
        if not before or not after:
            gaps.append("整理前后完整网表")
        else:
            errors.extend(f"{pin} 网络变化" for pin in sorted(before.keys() | after.keys())
                          if before.get(pin) != after.get(pin))
    if required is True:
        if not page:
            gaps.append("同版整页图")
        elif frames is None:
            gaps.append("图框与器件归属")
        elif not frames:
            errors.append("无独立功能框")
        elif any(not members for members in frames):
            errors.append("空框或器件无归属")
        gaps.append("放大核对中文标题、功能归属、跨线与文字遮挡、原生可编辑性")
    elif required is not False:
        gaps.append("图面要求")
    return result("07", "原理图", FAIL if errors else UNKNOWN if gaps else NA,
                  errors, gaps, "易误读或整理时误改接线", "先看整页和局部，再对照保存前后逐脚网表")
