"""Reviewed questions only. A model hint is not engineering evidence."""
import re

from .checks import HRO
from .operating import AMS, LEDS, HEADER, CAPS
from .regulators import DRV, PACKAGES
from .package_review import VERSION, guide as package_guide

SOURCES = {
    "PASTE": "TI TLV755P SBVS320D 附图 DRV0006A 第 48 页 4222173/D，0.125 mm 钢网示例与同版 GTP",
    "DRILL": "同版 Excellon PTH、NPTH 及 Via 表中心重合筛查，不比较完整槽轮廓",
    "03": "AMS1117 第 2–3 页表及注 4–5，TI TLV755P SBVS320D 第 6 页，仅对应测试点",
    "04": "AMS1117 第 2 页、第 3 页注 2、第 5 页表 1，TI SBVS320D 第 5 页，功率平衡，热阻示例不得移植",
    "05": "AMS1117 第 4 页 Stability，TI SBVS320D 第 3 页表 4-1 及脚注 1，分别适用",
    "06": "项目针序与保存脚网、符号，KENTO KT-0603R/YG 第 3 页，UNI-ROYAL V3 §2 及第 4 页",
    "09": "同版双层铜和金属化孔表，固定铜面断开试算，距离仅作本项目筛选",
    "MECH": "HRO TYPE-C-31-M-12 2020-12-08 第 1 页元件面推荐布局，5.79 ±0.05 mm",
    "TABLE": "同版 BOM、位置表、装配属性与保存对象，CSV 引号规则见 RFC 4180 §2",
    "01": "电流守恒，RUILON SP-PTC-005 A5 第 2–3 页仅用于区分 Ihold",
    "02": "USB Type-C 2.5 第 165、245 页表 4-28，HRO TYPE-C-31-M-12 2020-12-08 第 1 页，UNI-ROYAL V3 §2.3–2.4",
    "07": "板语默认图面规范，用户另有约定时按约定复核",
    "08": "项目要求，同版同侧丝印与阻焊开窗名义求交，板厂焊盘间距另核",
}
QUESTIONS = {
    "DRILL": (r"钻孔|孔表|重复孔|Excellon|\bN?PTH\b|\.DRL",
              "核对投产 ZIP 内 PTH、NPTH 和 Via 表。过孔是否已在主孔表里？按中心与孔径筛查，槽孔还要看完整轮廓。"),
    "PASTE": ("钢网|锡膏|分窗|GTP|stencil|solder paste",
              "按顶层 GTP 与裸露焊盘求交，核对连通开口数和覆盖率。DRV0006A 的 88% 是示例，制网前请贴装厂确认。"),
    "03": ("压差|掉压|最低输入|dropout|预载|最小负载|最低负载",
           "最低板端输入减去线束及保护压降后还剩多少余量？按精确版本、负载和结温查保证值，不能套典型值或可调版最小负载。"),
    "04": ("散热|热阻|温升|损耗|结温|thermal|发热",
           "同一负载在最高输入时损耗多少？核对地电流、封装、实际散热铜和气流，评估板热阻只能作试算。"),
    "05": ("电容|偏压|去耦|稳定性|capacitor|ESR",
           "逐端核对实际电容、极性、偏压、容差及温度下有效容量，按具体稳压器查 ESR 和稳定性要求。"),
    "06": ("针序|线束|极性|指示灯|限流|(?<![a-z])LED(?![a-z])|pinout|接口约定",
           "外部针序和每个指示灯对应哪路电源？对照板上标注与实际网名，按符号 A/K 追到串阻和供电网，核对 VF 测试条件。"),
    "09": (r"地孔|过孔|缝合|回流|屏蔽|via[s]?\b|stitching",
           "是否有屏蔽缝合要求？核对跨层、孤岛和局部回流，固定铜面试算不能批准删孔。"),
    "MECH": ("定位孔|插拔|板边|插合|连接器|机械|board edge",
             "按元件面核对插拔方向、定位孔中心与板边基准，另查插头和外壳包络。移位后核对 npthTrackScreen、重铺后的地脚连接和邻件丝印。"),
    "TABLE": ("BOM|位置表|贴装|混装|钢网|CSV|XLSX|pick.and.place",
              "逐行核对位号、数量、料号、坐标和角度，检查带逗号字段、混装器件与钢网。"),
    "01": ("连续电流|持续|同时负载|带载|供电|电源预算|保持电流|continuous|load current",
           "两路同时外载、板端输入范围、可用源电流和环境上限是多少？先核输入预算，再核压差、散热与温升，不能用保险丝保持值承诺持续输出。"),
    "02": ("USB[- ]?C|Type[- ]?C|受电|下拉|CC[12]|receptacle",
           "插座是分立受电还是控制器终端？按具体厂图逐脚追踪两根 CC 到地，核总等效阻值及双向插入，控制器先查内部终端。"),
    "07": ("原理图|分框|中文分区|图面|schematic",
           "预留图签，每区用可编辑细线框和左上编号中文标题。进 PCB 前核整页与局部的标题、跨线和文字遮挡，纯排版逐脚对照。"),
    "08": ("丝印|开窗|阻焊|Gerber|silkscreen|solder mask",
           "交付图和保存版是否一致？叠看同侧丝印和阻焊开窗，检查位号、封装线和极性，区分相交、相切、正净距及板外丝印。仅按工艺依据传 silk_limits，开窗与露铜焊盘分列。"),
}
STAGES = {
    "plan": ("01", "02", "07", "08", "09", "MECH", "TABLE", "03", "04", "05", "06", "DRILL", "PASTE"),
    "schematic": ("02", "07", "06", "01", "03", "04", "05"),
    "layout": ("MECH", "08", "04", "05", "06", "07", "PASTE"),
    "routing": ("09", "08"),
    "delivery": ("08", "TABLE", "09", "MECH", "07", "01", "02", "03", "04", "05", "06", "DRILL", "PASTE"),
    "uncertain": ("01", "02", "07", "08", "09", "MECH", "TABLE", "03", "04", "05", "06", "DRILL", "PASTE"),
    "cli": (),
}


def lookup(stage, task=None, role=None, mpn=None, footprint=None):
    targeted = package_guide(stage, task, role, mpn, footprint)
    if targeted is not None:
        return targeted
    order = STAGES[stage]
    if role is not None:
        order = [k for k in order if k in {"sink": ("02", "MECH"), "power": ("01","03","04","05","06","PASTE")}.get(role, ())]
    exact = mpn is not None or footprint is not None
    if exact:
        models = {HRO:("02","MECH"),AMS:("03","04","05"),
                  **{(n,p.supplier,p.footprint):("03","04","05","PASTE") if n==DRV else ("03","04","05")
                     for n,p in PACKAGES.items()},
                  HEADER:("06",),**{m:("06",) for m in LEDS},**{m:("05",) for m in CAPS}}
        allowed = next((rules for (part,_,fp),rules in models.items() if mpn==part
                        and (footprint is None or footprint==fp)), ())
        order = [k for k in order if k in allowed]
    if task and not exact and re.search(r"(?i)type-c-\w|\bC[0-9]{4,}\b", task):
        order = []
    if task:
        order = [k for k in order if re.search(QUESTIONS[k][0], task, re.I)]
    rows = [dict(rule=k, question=QUESTIONS[k][1], basis=SOURCES[k]) for k in order[:3]]
    if exact:
        for row in rows:
            row["model"] = mpn
        if rows and mpn in PACKAGES:
            rows[0]["packageEvidence"] = PACKAGES[mpn].evidence()
    if rows and exact and rows[0]["rule"] == "02":
        rows[0].update(model=HRO[0], footprint=HRO[2], pins="A5 对应 CC1，B5 对应 CC2，核对实物封装")
    return dict(version=VERSION, questions=rows, matched=bool(rows),
                next="按上述条件取证，不能凭指导判通过。" if rows else
                "没有匹配条目。核对角色、完整料号和封装，查原厂页表及保存对象，保持未核实。")
