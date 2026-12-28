"""Conditional engineering screens. Inputs are project assumptions, never approvals."""
from decimal import Decimal

from ..core.values import require
from .checks import HRO, PASS, FAIL, UNKNOWN, NA, result
from .regulators import DBV as TI, PACKAGES

AMS = ("AMS1117-3.3", "C6186", "SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR")

PTC = ("SMD0805P050TF/16", "C2965612", "F0805")
HEADER = ("PZ254V-11-03P", "C2937625", "HDR-TH_3P-P2.54-V-M_PZ254V-11-03P")
LEDS = {
    ("KT-0603R", "C2286", "LED-SMD_L1.6-W0.8-R-RD"): ("1", "2", 20),
    ("KT-0603YG", "C2289", "LED0603-RD"): ("2", "1", 10),
}
RESISTORS = {
    ("0603WAF4700T5E", "C23179", "R0603"): 470,
    ("0603WAF1200T5E", "C22787", "R0603"): 120,
    ("0603WAF6800T5E", "C23228", "R0603"): 680,
}
TANT = ("CA45-B-16V-22uF-K", "C503905", "CAP-SMD_L3.5-W2.8-FD")
CAPS = {
    ("CL21A475KAQNNNE", "C1779", "C0805"): ("4.7uF", 4.7),
    TANT: ("22uF", 22),
    ("CL21A106KAYNNNE", "C15850", "C0805"): ("10uF", 10),
    ("CC0603KRX7R9BB104", "C14663", "C0603"): ("100nF", .1),
}
BASE = {"rail5_mA", "rail3_mA", "internalMax_mA", "sourceMin_mA", "vinMin_V",
        "vinMax_V", "ambientMax_C", "simultaneous"}
REG = {"ref", "seriesOhm", "pathDrop_V", "outputMin_V", "outputMax_V", "outputAux_mA", "ground_mA", "tjMin_C", "tjMax_C",
       "thetaJA_C_W", "thetaSource"}
CAP_CASE = {"mpn", "bias_V", "tempMin_C", "tempMax_C", "biasRetention", "tempRetention"}


def valid_text(v):
    return isinstance(v, str) and 0 < len(v) <= 128 and v.strip() == v


def power_fields(case):
    """Only ask for missing inputs. Never populate the user's budget from a fixture."""
    reg = case.get("regulator", {})
    missing = sorted({"ref","ground_mA","outputAux_mA","tjMin_C","tjMax_C"} - reg.keys())
    if not {"seriesOhm","pathDrop_V"} & reg.keys():
        missing.append("seriesOhm | pathDrop_V")
    return dict(missingFields=sorted(BASE-case.keys()), missingRegulatorFields=missing,
                optionalRegulatorFields=["outputMin_V","outputMax_V","thetaJA_C_W","thetaSource"],
                units="外载与板载电流分别填 mA，路径压降 V 或电阻 Ω 二选一。simultaneous 为布尔值。")


def validate(data):
    require(isinstance(data, dict) and data.keys() <= BASE | {"regulator","pinout","indicators","capacitors"},
            "工况含未支持字段")
    reg = data.get("regulator", {})
    require(isinstance(reg, dict) and reg.keys() <= REG, "稳压工况字段错误")
    if reg:
        require(valid_text(reg.get("ref")), "需明确稳压器位号")
    require(reg.get("thetaSource", "scenario") in ("scenario","evaluation","datasheet"),
            "热阻仅可作假设、评估板或手册示例")
    require(type(data.get("simultaneous", False)) is bool, "同时负载需布尔值")
    for section, keys in ((reg,REG-{"ref","thetaSource"}), (data,BASE-{"simultaneous"})):
        for k in section.keys() & keys:
            v = section[k]
            require(type(v) in (int, float) and (-273.15 if k.endswith("_C") else 0) <= v <= 1e6, "工况数值无效 "+k)
    require(not {"pathDrop_V", "seriesOhm"} <= reg.keys(), "路径压降与串联电阻只能选一项")
    require(0 < reg.get("outputMin_V", 3.3) <= 3.3 <= reg.get("outputMax_V", 3.3),
            "输出预算上下限须覆盖标称 3.3 V")
    require(reg.get("tjMin_C",-273.15) <= reg.get("tjMax_C",1e6), "结温范围错误")
    for name in ("pinout","indicators","capacitors"):
        items = data.get(name,{})
        require(isinstance(items,dict) and len(items)<=64, "需按位号传入 "+name)
        for ref, obj in items.items():
            require(valid_text(ref), "位号错误")
            if name=="pinout":
                require(isinstance(obj,dict) and 0<len(obj)<=64 and
                        all(k.isdigit() and valid_text(v) for k,v in obj.items()), "针序应为脚号到网络")
            elif name=="indicators":
                require(valid_text(obj), "指示灯需指定期望电源网")
            else:
                require(isinstance(obj,dict) and obj.keys()<=CAP_CASE and valid_text(obj.get("mpn")),
                        "电容工况需精确料号")
                for k in obj.keys()-{"mpn"}:
                    v = obj[k]
                    low = -273.15 if k.endswith("_C") else 0
                    high = 1 if k.endswith("Retention") else 1e6
                    require(type(v) in (int,float) and low <= v <= high, "电容条件错误")
                require(obj.get("tempMin_C",-273.15)<=obj.get("tempMax_C",1e6), "电容温区错误")
    return data


def d(value):
    return Decimal(str(value))


def regulator(part):
    identity = part.get("verified", ())
    pins = part.get("pins", {})
    if (identity == AMS and part.get("maker")=="Advanced Monolithic Systems"
            and set(pins)=={"1","2","3","4"} and pins.get("1")=="GND" and pins.get("4")==pins.get("2")):
        model, vi, vo = AMS[0], pins.get("3"), pins.get("2")
    elif identity and identity[0] in PACKAGES:
        model = identity[0]
        package = PACKAGES[model]
        if package.match(part):
            return None
        vi, vo = (pins[str(package.pin_roles.index(role)+1)] for role in ("IN","OUT"))
    else:
        return None
    if vi and vo and len({vi,vo,"GND"})==3:
        return model, vi, vo


def path_to_input(parts, vi):
    for ref, jack in parts.items():
        if jack.get("verified") != HRO:
            continue
        net = jack["pins"].get("A4B9")
        if net == vi and vi and vi != "GND" and net == jack["pins"].get("B4A9"):
            return [ref,vi]
        if not net or net in (vi,"GND") or net!=jack["pins"].get("B4A9"):
            continue
        for f, fuse in parts.items():
            if fuse.get("verified")==PTC and set(fuse["pins"].values())=={net,vi}:
                return [ref,net,f,vi]


def dropout(model, vin, current, lo, hi, output=3.3):
    # Only the two documented test currents. No interpolation to a smaller load.
    head = d(vin)-d(output)
    facts = dict(available_V=float(head), marginState=UNKNOWN)
    if not (-40<=lo<=hi<=125):
        return facts
    if model==AMS[0] and 0<current<800:
        # Note 4 covers loads up to 0.8 A. Compare the full-load bound, without
        # inferring a measured dropout or a failure at the lighter current.
        facts.update(fullLoadReference_V=1.3, fullLoadMargin_V=float(head-d(1.3)))
        return facts
    if model==AMS[0] and current==800:
        limit = d(1.3)
    elif model in PACKAGES and current==500:
        limit = d(next(mv for upper,mv in PACKAGES[model].dropout_mV if hi<=upper))/1000
    else:
        return facts
    margin = head-limit
    facts.update(limit_V=float(limit),margin_V=float(margin),marginState=PASS if margin>=0 else FAIL)
    return facts


def losses(vin, current, ground, ambient, theta, output=3.3):
    # Constant target VOUT scenario, electrical power balance including ground current.
    power = ((d(vin)-d(output))*d(current) + d(vin)*d(ground))/1000
    facts = dict(loss_W=float(power), junctionLimit_C=125)
    if power>0:
        facts["thetaBudget_C_W"] = round(float((125-d(ambient))/power),4)
    if theta is not None and theta>0:
        temp = d(ambient)+power*d(theta)
        facts.update(scenarioRise_C=float(power*d(theta)), scenarioTj_C=float(temp), scenarioOverLimit=temp>125)
    return facts


def preload(parts, vo):
    facts = []
    for ref,p in parts.items():
        ohms = resistance(p)
        if ohms and set(p["pins"])=={"1","2"} and set(p["pins"].values())=={vo,"GND"}:
            facts.append(dict(ref=ref, ohm=ohms, nominal_mA=round(3300/ohms,4),
                              nominal_mW=round(10890/ohms,4)))
    return facts


def screens(ref, parts, config, case, budget, area):
    model, vi, vo = config
    reg = case.get("regulator",{})
    a = dict(model=model, inputNet=vi, outputNet=vo, target_V=3.3,
             preload=preload(parts,vo), marginState=UNKNOWN)
    if model in PACKAGES:
        package = PACKAGES[model]
        a["testPoint"] = package.code + " 3.3 V，500 mA，结温上限 85/125 °C 对应最大 215/238 mV"
        a["packageEvidence"] = package.evidence()
    if model==AMS[0]:
        a.update(testPoint="800 mA，输出变化 1%，典型 1.1 V、最大 1.3 V",
                 minimumLoad="固定版 4.75 V 负载调整率从 0 mA 起。10 mA 行不能推出必须加预载或可删预载。")
    b = dict(model=model, footprint=parts[ref]["verified"][2], outputTopCopper_mm2=area,
             boardThermalRating=UNKNOWN)
    common = ["确认内部负载分配及全温路径压降，输入预算不证明真实源能力"]
    if model in PACKAGES:
        b["thetaJA_JEDEC_C_W"] = PACKAGES[model].jedec_theta
        b["thermalPadNet"] = "GND" if "EP" in PACKAGES[model].pin_roles else None
    path = path_to_input(parts, vi)
    output_low, output_high = reg.get("outputMin_V",3.3), reg.get("outputMax_V",3.3)
    if (reg.get("ref")!=ref or not path or "demand_mA" not in budget or
            not {"pathDrop_V","seriesOhm"} & reg.keys() or
            not {"outputAux_mA","ground_mA"}<=reg.keys()):
        common.append("指定稳压器、USB-C 直通或串联保护路径、同时负载、路径压降或串联电阻、板载输出和地电流")
    elif d(reg["outputAux_mA"])+d(reg["ground_mA"])>d(case["internalMax_mA"]):
        common.append("工况冲突：板载输出加地电流超出内部预算")
    else:
        current = d(case["rail3_mA"])+d(reg["outputAux_mA"])
        drop = (d(reg["pathDrop_V"]) if "pathDrop_V" in reg else
                d(budget["demand_mA"])*d(reg["seriesOhm"])/1000)
        vin = d(case["vinMin_V"])-drop
        a.update(pathDrop_V=float(drop),outputBudget_V=output_high)
        b.update(outputBudget_V=output_low)
        for facts in (a,b):
            facts.update(inputPath=path, output_mA=float(current), ground_mA=reg["ground_mA"])
        a.update(pinMinimumScenario_V=float(vin), available_V=float(vin-d(output_high)))
        if "tjMin_C" in reg and "tjMax_C" in reg:
            a.update(dropout(model,vin,current,reg["tjMin_C"],reg["tjMax_C"],output_high))
        vmax = case["vinMax_V"]
        if vmax>=3.3:
            theta = reg.get("thetaJA_C_W")
            if model in PACKAGES and reg.get("thetaSource")=="datasheet" and theta != PACKAGES[model].jedec_theta:
                common.append("热阻与当前封装手册不符，不计算结温")
                theta = None
            b.update(losses(vmax,current,reg["ground_mA"],case["ambientMax_C"],theta,output_low))
            b.update(inputUpper_V=vmax, ambient_C=case["ambientMax_C"],
                     thetaJA_C_W=theta,thetaSource=reg.get("thetaSource","scenario"))
            if model==AMS[0]:
                # AMS1117 note 2 uses differential times output current, not total heat.
                load_loss = (d(vmax)-d(3.3))*current/1000
                b.update(regulationTestPower_W=float(load_loss), regulationTestLimit_W=1.2,
                         aboveRegulationTestLimit=load_loss>d(1.2))
        if current>(800 if model==AMS[0] else 500) or vmax>(15 if model==AMS[0] else 5.5):
            common.append("电流或电压超出本项适用范围，不外推器件性能")
            a["marginState"] = UNKNOWN
    need = list(common)
    if "fullLoadMargin_V" in a:
        need.append("与 800 mA 最大压差比较仅作保守预算，负值不能证明当前较小负载已掉压")
    elif a["marginState"]==UNKNOWN:
        need.append("缺对应负载及结温范围的保证压差，不以典型值外推")
    if a.get("available_V",1)<=0:
        a["insufficientInput"] = True
    thermal = []
    if b.get("aboveRegulationTestLimit"):
        thermal.append("超出 SOT-223 线性及负载调整率保证的功耗条件，不能靠示例热阻放行")
    if b.get("scenarioOverLimit") or b.get("thetaBudget_C_W",1)<=0:
        thermal.append("给定热假设超温或无温升余量，先复核负载、环境和散热方案")
    return [result("03",ref,FAIL if a.get("insufficientInput") or a["marginState"]==FAIL else UNKNOWN,
                   a,need,"给定工况缺少稳压余量时可能掉压",
                   "在最低板端电压和同时负载下测稳压器输入、输出及瞬态，负余量仅表示预算不足"),
            result("04",ref,UNKNOWN,b,common+thermal+["实际板热阻、气流、铜厚、邻件发热及稳态实测"],
                   "按输出下沿预算及最高输入估算，示例热阻不能保证连续输出",
                   "最高输入与环境同时带载测温，比较实板热阻与允许热阻，核对结温")]


def capacity_test(nominal, effective_value):
    return PASS if d(nominal)>=1 and d(effective_value)>d(.47) else FAIL


def effective(model, nominal, mpn, condition, voltage, temperature):
    # A scenario only. Retained fractions exclude initial part tolerance.
    if model not in PACKAGES:
        return {"capacityTest":NA}
    if nominal<1:
        return {"capacityTest":FAIL}
    if (not condition or set(condition)!=CAP_CASE or condition["mpn"]!=mpn or
            voltage is None or voltage<=0 or temperature is None or condition["bias_V"]<voltage or
            not condition["tempMin_C"]<=temperature<=condition["tempMax_C"] or
            not all(0<=condition[k]<=1 for k in ("tempRetention","biasRetention"))):
        return {"capacityTest":UNKNOWN}
    value = d(nominal)*d(.9)*d(condition["biasRetention"])*d(condition["tempRetention"])
    return dict(effectiveScenario_uF=float(value), capacityTest=capacity_test(nominal,value))


def capacitance(ref, config, parts, case):
    model, vi, vo = config
    facts, errors = [], []
    for side, rail in (("IN",vi),("OUT",vo)):
        caps = []
        for name,p in parts.items():
            identity = p.get("verified")
            pins = p["pins"]
            if identity not in CAPS or set(pins)!={"1","2"} or set(pins.values())!={rail,"GND"}:
                continue
            value, nominal = CAPS[identity]
            row = dict(ref=name,mpn=identity[0],nominal_uF=nominal)
            if p.get("value")!=value or p.get("tolerance")!="±10%":
                row["conflict"] = "料号、容量或容差冲突"
            else:
                row["toleranceLow_uF"] = float(d(nominal)*d(.9))
            if identity==TANT:
                row["positiveNet"] = pins.get("1")
                if pins.get("1")!=rail:
                    errors.append(name+" 正极未接 "+rail)
            elif "conflict" not in row:
                limits = case.get("regulator", {})
                bias = case.get("vinMax_V") if side=="IN" else (
                    limits.get("outputMax_V",3.3) if limits.get("ref")==ref else 3.3)
                row.update(effective(model,nominal,identity[0],case.get("capacitors",{}).get(name),
                                     bias,case.get("ambientMax_C")))
            caps.append(row)
        primary = [c["ref"] for c in caps if "conflict" not in c and c["nominal_uF"]>=1
                   and c.get("positiveNet",rail)==rail and
                   (side!="OUT" or model!=AMS[0] or c["mpn"]==TANT[0])]
        facts.append(dict(side=side,rail=rail,capacitors=caps,primaryCandidates=primary))
    notes = ["核对两端实际偏压、温度、容差、老化、ESR 及启动和阶跃波形"]
    if model in PACKAGES:
        notes.append("每端标称至少 1 µF，有效严格大于 0.47 µF。单件试算不合并未知并联件，保留率未经认证")
    else:
        notes.append("输出 22 µF 固体钽为手册覆盖方案，不套用 TLV755P 阈值，其他方案须重查稳定性")
    for end in facts:
        if not end["capacitors"]:
            notes.append(end["side"]+" 未找到已匹配的对地电容")
        elif not end["primaryCandidates"]:
            notes.append(end["side"]+" 缺已匹配的主电容方案，旁路小电容不能单独证明稳定性")
    return result("05",ref,FAIL if errors else UNKNOWN,facts,notes,"极性、有效容量和环路稳定性风险",
                  "核对料号及两端回路，换型号或工况后重新取证", errors=errors, stabilityVerified=False)


def resistance(part):
    value = RESISTORS.get(part.get("verified"))
    if value and part.get("value")==f"{value}Ω" and part.get("tolerance")=="±1%":
        return value


def led_math(ohms, voltage, test):
    high = 1000*(voltage-1.8)/(ohms*.99)
    short = 1000*voltage**2/(ohms*.99)
    peak_vf = min(2.4,max(1.8,voltage/2))
    peak = 1000*peak_vf*(voltage-peak_vf)/(ohms*.99)
    return dict(resistance_Ohm=ohms, scenario_V=voltage, vfRange_V=[1.8,2.4], vfTest_mA=test,
                vfTest_C=25, currentScenario_mA=[round(1000*(voltage-2.4)/(ohms*1.01),4),
                                                 round(high,4)],
                ledPeakScenario_mW=round(peak,4), resistorShortScenario_mW=round(short,4),
                ledLimitRisk=high>25 or peak>40, resistorShortRisk=short>100,
                currentGuaranteed=False)


def indicator(ref, parts, wanted, rails, case):
    part = parts.get(ref,{})
    facts = dict(expectedRail=wanted)
    def report(state, reason):
        return result("06",ref,state,facts,[reason] if reason else [],
                      "指示灯可能反接、错轨或缺限流",
                      "核对原理图符号和实物 A/K、限流阻值、全温曲线及短路功耗，试算不保证电流",
                      scope="独立高侧串阻、LED 阴极直接接地，结论仅限接线")
    entry = LEDS.get(part.get("verified"))
    if not entry or part.get("maker")!="KENTO":
        return report(UNKNOWN,"灯珠身份待核")
    a,k,test = entry
    if part.get("names")!={a:"A",k:"K"}:
        return report(UNKNOWN,"保存符号 A/K 缺失或与已核映射冲突")
    pin = part["pins"]
    anode, cathode = pin.get(a),pin.get(k)
    facts.update(anode=ref+"."+a,cathode=ref+"."+k,anodeNet=anode,cathodeNet=cathode,
                 symbolTitle=part.get("symbolTitle"))
    if not anode or not cathode:
        return report(FAIL if wanted else UNKNOWN,"缺连接，确认是否要求该指示灯")
    if anode=="GND" and cathode!="GND":
        return report(FAIL if wanted or cathode in rails else UNKNOWN,"阳极接地，核对供电方向")
    if cathode!="GND":
        return report(UNKNOWN,"非直接接地方案")
    if anode in rails:
        return report(FAIL,"阳极直连电源，未串限流")
    peers = [(name,p,n) for name,p in parts.items() if name!=ref
             for n,net in p["pins"].items() if net==anode]
    if not peers and wanted:
        return report(FAIL,"阳极悬空，缺串联供电支路")
    if len(peers)!=1:
        return report(UNKNOWN,"串联中点未找到唯一支路")
    name,r,n = peers[0]
    ohms = resistance(r)
    if not ohms or set(r["pins"])!={"1","2"}:
        return report(UNKNOWN,"串阻型号、阻值或容差待核")
    source = r["pins"]["2" if n=="1" else "1"]
    facts.update(resistor=name,actualRail=source)
    if source in rails:
        voltage = case.get("vinMax_V") if rails[source]=="IN" else 3.3
        if voltage and voltage>=2.4:
            facts.update(led_math(ohms,voltage,test))
    if wanted and source!=wanted:
        return report(FAIL,"供电与约定不符")
    if source not in rails:
        return report(UNKNOWN,"供电源未识别")
    if facts.get("ledLimitRisk") or facts.get("resistorShortRisk"):
        return report(UNKNOWN,"试算超出灯珠 25 mA / 40 mW 或短路时电阻 100 mW，复核限流和降额")
    return report(PASS if wanted else UNKNOWN,None if wanted else "待确认指示灯供电约定")


def header(ref, part, expected, labels):
    actual = part.get("pins",{})
    observed = dict(actual=actual,expected=expected,nearbyLabelCandidates=labels)
    missing, wrong = [], []
    if not actual or part.get("verified")!=HEADER:
        missing.append("未匹配已核排针型号、封装或针脚")
    elif expected:
        wrong = sorted(k for k in set(actual)|set(expected) if actual.get(k)!=expected.get(k))
    else:
        missing.append("未指定外部完整针序，不能按位号猜测")
    observed["labelMismatch"] = sorted(k for k,v in labels.items() if actual.get(k)!=v)
    if observed["labelMismatch"]:
        missing.append("邻近标注与实际网名不同，需看图核对")
    observed["pinMismatch"] = wrong
    return result("06",ref,FAIL if wrong else UNKNOWN if missing else PASS,observed,missing,
                  "线束对调或标注误导", "按外部约定核对插接视角、脚号和实际网络，复查制造丝印",
                  scope="约定为完整脚号到网络名，邻近文字仅作候选")


def label_candidates(board, ref):
    if ref not in board.parts:
        return {}
    from ..easyeda.board import xy
    from math import dist
    pads = {n:s.centroid.coords[0] for _,n,_,_,s in board.pad_primitives(board.parts[ref])}
    hits = {}
    for (kind,_),t in board.pcb.items():
        if (kind!="STRING" or t.get("layerId")!=3 or t.get("origin")!="CENTER_MIDDLE"
                or t.get("mirror") or t.get("angle")!=0 or not t.get("text")):
            continue
        point = xy(t["x"],t["y"])
        near = sorted((dist(center,point),n) for n,center in pads.items())
        if near and near[0][0]<=2.5 and (len(near)==1 or near[1][0]-near[0][0]>.5):
            hits.setdefault(near[0][1],[]).append(t["text"])
    return {n:v[0] for n,v in hits.items() if len(v)==1}


def top_area(board, art, ref, config, verified):
    if not art or not verified:
        return None
    from .fabrication import copper
    try:
        shapes,_ = copper(art["GTL"])
        centers = [s.centroid for _,_,net,_,s in board.pad_primitives(board.parts[ref]) if net==config[2]]
        return round(sum(s.area for s in shapes if any(s.contains(p) for p in centers)),4)
    except Exception:
        return None


def operating(board, parts, case, budget, art, copper_verified, conflict):
    rows, rails = [], {}
    wanted = case.get("regulator",{}).get("ref")
    targets = {r for r,p in parts.items() if p["tableIdentity"] and
               (p["tableIdentity"][0] in PACKAGES or str(p["tableIdentity"][0]).upper().startswith(("AMS1117","TLV755")))}
    if wanted:
        targets.add(wanted)
    for ref in sorted(targets):
        config = regulator(parts.get(ref,{}))
        if not config:
            item = parts.get(ref, {})
            mpn, supplier, footprint = item.get("tableIdentity") or (None, None, None)
            mismatch = []
            if mpn != AMS[0] and mpn not in PACKAGES:
                mismatch.append("精确料号未收录，需独立核对该封装的原厂资料")
            else:
                expected = AMS[2] if mpn == AMS[0] else PACKAGES[mpn].footprint
                if footprint != expected:
                    mismatch.append("封装应为 " + expected)
                if not item.get("verified"):
                    mismatch.append("器件库与保存版身份未确认")
                if not mismatch and mpn in PACKAGES:
                    mismatch.extend(PACKAGES[mpn].match(item))
                if not mismatch:
                    mismatch.append("核对制造商、商城编号、脚号与引脚网络")
            for rule in ("03","04","05"):
                rows.append(result(rule,ref,UNKNOWN,[],mismatch.copy(),
                                   "不能沿用其他稳压器参数","核对精确料号、接地、使能和散热片接线",
                                   observed=dict(mpn=mpn, supplier=supplier, footprint=footprint, pins=item.get("pins", {}))))
            continue
        _,vi,vo = config
        if len(targets)==1:
            rails = {vi:"IN",vo:"OUT"}
        area = top_area(board,art,ref,config,copper_verified)
        rows.extend(screens(ref,parts,config,case,budget,area))
        rows.append(capacitance(ref,config,parts,case))
        for row in rows[-3:]:
            row["observed"] = dict(mpn=config[0], footprint=parts[ref]["verified"][2],
                                   supplier=parts[ref]["verified"][1], pins=parts[ref]["pins"])
    pinout, indicators = case.get("pinout",{}),case.get("indicators",{})
    for ref in sorted(pinout.keys() | {r for r,p in parts.items() if p["tableIdentity"]==HEADER}):
        rows.append(header(ref,parts.get(ref,{}),pinout.get(ref),label_candidates(board,ref)))
    for ref in sorted(indicators.keys() | {r for r,p in parts.items() if p["tableIdentity"] in LEDS}):
        rows.append(indicator(ref,parts,indicators.get(ref),rails,case))
    for row in rows:
        row.update(conditionalOnly=True, sourceAuthenticated=False)
        if conflict:
            if row["state"]==PASS:
                row["state"]=UNKNOWN
            if row["rule"]=="03" and row["facts"] and row["facts"]["marginState"]==PASS:
                row["facts"]["marginState"]=UNKNOWN
            if row["rule"]=="05":
                for end in row["facts"]:
                    for cap in end["capacitors"]:
                        if cap.get("capacityTest")==PASS:
                            cap["capacityTest"]=UNKNOWN
            row["missing"].append("先消除资料冲突，暂停采用试算结果")
    return rows
