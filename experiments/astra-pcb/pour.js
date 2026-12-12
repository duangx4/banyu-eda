const {mode, pcbId, path, vias, expected, projectId} = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project || !await eda.dmt_Project.waitForReady(project.uuid, 10000)) throw Error('project not ready');
const boards = await eda.dmt_Board.getAllBoardsInfo();
if (boards.length !== 1 || boards[0].pcb.uuid !== pcbId) throw Error('wrong board');
const tab = await eda.dmt_EditorControl.openDocument(pcbId);
if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) throw Error('PCB not ready');
async function guard() {
    const current = await eda.dmt_SelectControl.getCurrentDocumentInfo();
    if (current?.uuid !== pcbId || current.parentProjectUuid !== project.uuid ||
        (projectId && project.uuid !== projectId)) throw Error('unexpected PCB: '+JSON.stringify(current));
}
await guard();
const layers = [1,2];
async function ground() {
    const result = [];
    for (const layer of layers) result.push({layer,
        lines:await eda.pcb_PrimitiveLine.getAllPrimitiveId('GND',layer),
        arcs:await eda.pcb_PrimitiveArc.getAllPrimitiveId('GND',layer),
        polys:await eda.pcb_PrimitivePolyline.getAllPrimitiveId('GND',layer)});
    return result;
}
const before = await ground();
const zones = await eda.pcb_PrimitivePour.getAll();
const report = {project:project.uuid, pcb:pcbId, before, initialPours:zones.length,
    initialVias:await eda.pcb_PrimitiveVia.getAllPrimitiveId('GND')};
if (mode === 'apply') {
    const ids = before.flatMap(g=>g.lines).sort();
    if (JSON.stringify(ids)!==JSON.stringify(expected.sort()) || zones.length ||
        before.some(g=>g.arcs.length || g.polys.length)) throw Error('ground geometry changed');
    for (const layer of layers) {
        await guard();
        const border = eda.pcb_MathPolygon.createPolygon(path);
        if (!border) throw Error('invalid outline');
        const z = await eda.pcb_PrimitivePour.create('GND',layer,border,'solid',false,
            layer===1?'GND_TOP':'GND_BOTTOM',1,10,false);
        if (!z || z.getState_Net()!=='GND' || z.getState_Layer()!==layer) throw Error('zone not created');
        zones.push(z);
    }
    await guard();
    if (!await eda.pcb_PrimitiveLine.delete(ids)) throw Error('could not remove ground traces');
    for (const [x,y] of vias) {
        await guard();
        if (!await eda.pcb_PrimitiveVia.create('GND',x/.0254,-y/.0254,.35/.0254,.70/.0254)) throw Error('via');
    }
    report.rebuilt = [];
    for (const z of zones) {
        await guard();
        const fill = await z.rebuildCopperRegion();
        report.rebuilt.push(fill?.getState_PourFills().length ?? 0);
    }
}
report.after = await ground();
report.vias = await eda.pcb_PrimitiveVia.getAllPrimitiveId('GND');
report.errors = await eda.pcb_Drc.check(true,false,true);
report.fills = [];
for (const z of await eda.pcb_PrimitivePour.getAll()) {
    const fill = await z.getCopperRegion();
    report.fills.push({layer:z.getState_Layer(), name:z.getState_PourName(), net:z.getState_Net(),
        method:z.getState_PourFillMethod(), islands:z.getState_PreserveSilos(), count:fill?.getState_PourFills().length ?? 0});
}
if (mode==='apply') {
    await guard();
    if (!await eda.pcb_Document.save()) throw Error('save failed');
}
return report;
