// Both phases run in separate headless sessions on the same disposable project.
const {pcbId, sheetId, ref, before, target} = input;
if (!['place', 'reopen'].includes(phase) || board.pcb.uuid !== pcbId || page.uuid !== sheetId ||
    (await eda.dmt_Board.getAllBoardsInfo()).length !== 1 || board.schematic.page.length !== 1)
    throw Error('ambiguous project or wrong PCB');
await open(page.uuid);
if (!(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000})).ok) throw Error('schematic sync');
await guard(sheetId);
const erc = await eda.sch_Drc.check(true,false,true);
if (!Array.isArray(erc) || erc.length) throw Error('ERC');
const bom = await file(await eda.sch_ManufactureData.getBomFile('layout','csv'));
await open(pcbId);
const partsApi = eda.pcb_PrimitiveComponent;
const matches = (await partsApi.getAll()).filter(c => c.getState_Designator() === ref);
const expected = phase === 'place' ? before : target;
const c = matches[0];
if (matches.length !== 1 || c.getState_PrimitiveId() !== before.id || c.getState_PrimitiveLock() !== false ||
    !(Math.abs(c.getState_X()*.0254-expected.xMm) < .00001 &&
      Math.abs(-c.getState_Y()*.0254-expected.yMm) < .00001 &&
      Math.abs((c.getState_Rotation()-expected.angle+900)%360-180) < .00001))
    throw Error('unexpected component identity, lock or position');
if (phase === 'place') {
    const baseline = await eda.pcb_Drc.check(true,false,true);
    if (!Array.isArray(baseline) || baseline.length) throw Error('baseline DRC');
    await guard(pcbId);
    if (!await partsApi.modify(before.id, {x:target.xMm/.0254, y:-target.yMm/.0254, rotation:target.angle}))
        throw Error('component move');
    await guard(pcbId);
    for (const zone of await eda.pcb_PrimitivePour.getAll())
        if (!await zone.rebuildCopperRegion()) throw Error('repour');
    await guard(pcbId);
    if (!await eda.pcb_Document.save()) throw Error('PCB save');
}
await guard(pcbId);
const errors = await eda.pcb_Drc.check(true,false,true);
const detailed = await eda.pcb_Drc.checkDetailed({includeGroups:true});
const all = await pcbs();
await guard(pcbId);
return {pcbId, sheetId, erc, errors, detailed, all, files:{[phase+'.csv']:bom}};
