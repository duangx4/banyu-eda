# 将两面的 GND 走线替换为实心铺铜

## 操作顺序

1. 在目标 PCB 上分别枚举顶、底层的 GND 直线、圆弧和折线。按图元类型记录需移除的 ID 和几何，另记原有地过孔和铜区。通常保留地过孔以连接两面。已有 GND 铜区应复用；局部铜区、分割地和禁布区需按当前设计处理。
2. 读取真实板框路径和内开槽。简单矩形可直接采用板框路径；异形板按实际轮廓和开槽检查生成的铜。沿用该板对板边、异网、热焊盘的间距规则。以 `pcb_MathPolygon.createPolygon(path)` 构造 API 所需的多边形对象，再将对象传给 `pcb_PrimitivePour.create()`。若运行环境未注入枚举全局量，按已加载文档解析枚举值，层 ID 与图层表相互核实。
3. 为需要修改的信号层创建或更新 GND 实心铺铜。常规整面地铜可关闭保留孤岛。核对范围、层、网络后，按各图元类型的 `delete(ids)` 仅删除已记录的目标走线；保留焊盘、地过孔、别的网络和板框。遇到超时先回读目标 ID 和铜区，依据已完成的部分继续。
4. 对每个受影响的铜区执行 `await zone.rebuildCopperRegion()`。核对返回的填充对象及其 `getState_PourFills()`，随后进行严格 DRC。创建了铺铜边界，或能看到多个填充片段，都不足以证明地焊盘已连通。
5. 如报地焊盘断开，在该焊盘附近检查铜颈、焊盘热连接、上下两层异网走线及钻孔间距。需要时在可连到对侧连续地铜的位置布置缝合过孔，优先放在焊盘外。新增或移动后重建两面并复查。若连续试位仍无法连接，应重新检查可用铜区及规则，避免在相同条件下循环尝试。
6. 保存后核对顶、底层剩余 GND 走线数、实际铜区与填充、地过孔增量，以及严格 DRC。用修改前后的图元 ID、网络、层、几何和属性验证其他走线及板框均保持原状。若局部调整后未能得到可用版本，按基线恢复本次受影响的铜区与走线，或明确告知用户当前保存状态及遗留错误。

## 只读复查片段

以下代码在已确认的嘉立创EDA目标 PCB 窗口中执行。它从现有 GND 铜区取得层 ID。将结果与修改前记录的顶、底层 ID 对照，两面都应出现。

```javascript
const zones = await eda.pcb_PrimitivePour.getAll('GND');
const filled = await eda.pcb_PrimitivePoured.getAll();
const layers = [];
for (const zone of zones) {
  const layer = zone.layer;
  const lines = await eda.pcb_PrimitiveLine.getAllPrimitiveId('GND', layer);
  const arcs = await eda.pcb_PrimitiveArc.getAllPrimitiveId('GND', layer);
  const polylines = await eda.pcb_PrimitivePolyline.getAllPrimitiveId('GND', layer);
  const copper = filled.find(item => item.primitiveId === zone.primitiveId);
  layers.push({
    layer, name: zone.pourName, fillMethod: zone.pourFillMethod,
    remainingTracks: lines.length + arcs.length + polylines.length,
    fillCount: copper?.getState_PourFills().length ?? 0
  });
}
const errors = await eda.pcb_Drc.check(true, false, true);
return { layers, errors: errors.map(group => [group.name, group.count]) };
```

## 本次练习板的实测结果

70 × 35 mm 温湿度显示板有 32 个器件、161 个引脚和 50 个网络。双电池盒位于背面，翻转其中一个后，串联端在同侧。布局时将电池盒横移，消除了其通孔与正面晶振焊盘的冲突。

更改地铜时移除了顶层 35 段、底层 39 段 GND 线。第一次重建后，DRC 报告 C25 地焊盘断开。新增地过孔的首个位置离旁边的 3V 焊盘太近；调整过孔位置并重建后，两个 GND 铜区连通，严格 DRC 清零。最终有 21 个地过孔，其他网络的 364 段走线均保留。这里的尺寸、数量和器件位号仅用于说明排查过程。
