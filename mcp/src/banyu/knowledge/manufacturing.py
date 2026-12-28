"""Screen actual positive paste and metric drill layers, without editing manufacturing data."""
from collections import Counter

from shapely import union_all
from shapely.affinity import scale

from ..core.values import require
from .checks import FAIL, UNKNOWN, result
from .fabrication import drills
from .regulators import DOCUMENT_SHA256, DRV, PACKAGES
from .silk import layer

PTH = "Drill_PTH_Through.DRL"
NPTH = "Drill_NPTH_Through.DRL"
VIA = "Drill_PTH_Through_Via.DRL"


def paste_metrics(pad, apertures):
    """Count disjoint printed areas, not repeated flashes. Geometry is in mm."""
    require(pad.is_valid and pad.area>0, "无效裸露焊盘")
    hits = [p for p in apertures if p.intersection(pad).area>1e-9]
    merged = union_all(hits)
    printed = merged.intersection(pad)
    count = 0 if printed.is_empty else sum(g.area>1e-9 for g in getattr(printed,"geoms",[printed]))
    return dict(windows=count, padArea_mm2=round(pad.area,5), printedArea_mm2=round(printed.area,5),
                coveragePct=round(100*printed.area/pad.area,3),
                outsidePad_mm2=round(merged.difference(pad).area,5))


def paste(board, ref, art):
    require("GTP" in art, "缺顶层钢网 GTP")
    (pad,) = [s for _,n,_,side,s in board.pad_primitives(board.parts[ref]) if n=="7" and side==1]
    # Saved board Y is down. Gerber Y is up.
    pad = scale(pad,1,-1,origin=(0,0))
    facts = paste_metrics(pad,layer(art["GTP"]))
    facts.update(pad=ref+".7", centerMm=[round(v,5) for v in pad.centroid.coords[0]],
                 coordinateSystem="Gerber mm, Y up", exampleCoveragePct=88, exampleThickness_mm=.125,
                 differencePp=round(facts["coveragePct"]-88,3), sourceSha256=DOCUMENT_SHA256)
    notes = ["钢网厚度、开口、锡膏及空洞率需贴装厂复核"]
    if not facts["windows"]:
        notes.append("裸露焊盘未见钢网开口，核对坐标及工艺")
    elif facts["windows"]==1:
        notes.append("单一连通开口，需对照 TI 分窗示例复核")
    if facts["outsidePad_mm2"]>.001:
        notes.append("相交钢网图形越出焊盘，排查偏移或相邻焊盘连窗")
    return result("PASTE",ref,UNKNOWN,facts,notes,"底部焊点浮高、空洞或桥连",
                  "确认工艺后再制网，示例覆盖率不是强制阈值",fabricationApproved=False)


def drill_overlap(art, unrecognized=()):
    """Screen center coincidences only. Do not infer slot equivalence from midpoint alone."""
    holes = {}
    for name in (PTH, NPTH, VIA):
        if name in art:
            points = drills(art[name], name!=NPTH)
            require(0<len(points)<=2048, "孔表为空或超限")
            holes[name] = Counter((round(p.x,5),round(-p.y,5),round(size,5)) for p,size in points)
    require(PTH in holes, "缺 PTH 主孔表")
    seen, hits = {}, []
    for name, entries in holes.items():
        for (x,y,size), count in entries.items():
            prior = seen.get((x,y))
            if prior or count>1:
                hits.append(dict(centerMm=[x,y],diameterMm=size,file=name,occurrences=count,
                                 priorFile=prior[0] if prior else name,priorDiameterMm=prior[1] if prior else size))
            seen.setdefault((x,y),(name,size))
    facts = dict(counts={k:v.total() for k,v in holes.items()}, overlapLocations=len({tuple(h["centerMm"]) for h in hits}),
                 examples=hits[:12], viaTableSubset=holes[VIA]<=holes[PTH] if VIA in holes else None,
                 scope="制造包内已识别孔表，按中心坐标 0.00001 mm 分组，槽孔仅比较中点，子集仅按中心和孔径比较")
    missing = ["核对实际投产孔表、槽形和加工公差"]
    if unrecognized:
        facts.update(unrecognizedCount=len(unrecognized),unrecognized=list(unrecognized[:12]))
        missing.append("有未识别的 DRL 文件，未纳入重复孔比对")
    if hits:
        missing.append("孔中心重复，禁止未经核实将多个孔表叠加投产")
    if NPTH not in holes:
        missing.append("未发现 NPTH 文件，确认是否需要")
    return result("DRILL","制造包孔表",FAIL if hits else UNKNOWN,facts,missing,
                  "重复钻孔或孔属性冲突","核对来源及孔径，逐层确认投产清单，不自动删孔")


def targets(parts):
    package = PACKAGES[DRV]
    for ref,part in parts.items():
        if part.get("verified")== (DRV,package.supplier,package.footprint):
            yield ref
