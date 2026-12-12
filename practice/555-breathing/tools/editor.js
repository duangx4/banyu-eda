// A fresh headless session opens the native project for every phase.
const {phase, change} = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
const [board] = await eda.dmt_Board.getAllBoardsInfo();
const page = board.schematic.page[0];

async function openDoc(uuid) {
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) {
        throw Error('Document unavailable: ' + uuid);
    }
}

async function stableSch() {
    const result = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 40000});
    if (!result.ok) throw Error('Schematic did not settle');
}
async function encode(file) {
    if (!file?.size) throw Error('Empty export');
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(Error('Cannot read export'));
        reader.onload = () => resolve({size:file.size, base64:reader.result.split(',')[1]});
        reader.readAsDataURL(file);
    });
}
await openDoc(page.uuid);
await stableSch();
if (phase === 'schematic-preview') {
    return await encode(await eda.sch_ManufactureData.getPngFile('Breathe', {width:4800}));
}
const parts = (await eda.sch_PrimitiveComponent.getAll()).filter(p => p.getState_Designator());
if (phase === 'save') {
    if (!await eda.sch_Document.save()) throw Error('Schematic save failed');
    const persisted = await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid, timeoutMs:40000});
    if (!persisted.ok || persisted.value?.notApplicable) throw Error('No native schematic save');
    await openDoc(board.pcb.uuid);
    if (!await eda.pcb_Document.save()) throw Error('PCB save failed');
    return {schematic:true, pcb:true};
}
if (phase === 'sync') {
    await openDoc(board.pcb.uuid);
    const imported = await eda.pcb_Document.importChanges(board.schematic.uuid, true);
    if (!imported || !await eda.pcb_Document.save()) throw Error('PCB netlist import/save failed');
    return {imported};
}
if (phase === 'revise') {
    const item = parts.find(p => p.getState_Designator() === change.ref);
    const previous = item?.getState_OtherProperty();
    if (previous?.Value !== (change.previousValue ?? '1.5M')) throw Error('Wrong timing resistor baseline');
    if (change.timingCapacitorValue !== undefined) {
        const capacitor = parts.find(p => p.getState_Designator() === 'C3');
        if (capacitor?.getState_OtherProperty()?.Value !== change.timingCapacitorValue) {
            throw Error('Timing capacitor changed since planning');
        }
    }
    const properties = {Value:change.value, 'Manufacturer Part':change.mpn};
    const result = await eda.sch_SourcePrimitiveComponent.update({
        projectId:project.uuid, schematicName:board.schematic.name, pageName:page.name,
        primitiveId:item.getState_PrimitiveId(), properties
    });
    if (!result.ok) throw Error(JSON.stringify(result));
    await stableSch();
    if (!await eda.sch_Document.save()) throw Error('Schematic save failed');
    const persisted = await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid, timeoutMs:40000});
    if (!persisted.ok || persisted.value?.notApplicable) throw Error('No native disk write');
    await openDoc(board.pcb.uuid);
    const pcbPart = (await eda.pcb_PrimitiveComponent.getAll()).find(p => p.getState_Designator() === change.ref);
    if (!pcbPart) throw Error('Missing timing resistor on PCB');
    const updated = await eda.pcb_PrimitiveComponent.modify(pcbPart.getState_PrimitiveId(), {
        name:change.value, manufacturerId:change.mpn
    });
    const imported = updated && await eda.pcb_Document.importChanges(board.schematic.uuid, true);
    if (!imported || !await eda.pcb_Document.save()) throw Error('PCB component update failed');
    return {ref:change.ref, value:change.value, persisted:persisted.value};
}
const schematic = parts.map(p => ({ref:p.getState_Designator(), id:p.getState_PrimitiveId(),
    name:p.getState_Name(), footprint:p.getState_Footprint()?.name,
    manufacturerPart:p.getState_ManufacturerId(), properties:p.getState_OtherProperty()}));
const bom = await encode(await eda.sch_ManufactureData.getBomFile('Breathe','csv'));
const netlist = await encode(await eda.sch_ManufactureData.getNetlistFile('Breathe','JLCEDA'));
const erc = await eda.sch_Drc.check(true, false, true);
await openDoc(board.pcb.uuid);
const footprints = (await eda.pcb_PrimitiveComponent.getAll()).map(p => ({
    ref:p.getState_Designator(), name:p.getState_Name(), footprint:p.getState_Footprint()?.name,
    x:p.getState_X(), y:p.getState_Y(), rotation:p.getState_Rotation(), layer:p.getState_Layer()
}));
let drc;
try { drc = await eda.pcb_Drc.checkDetailed({includeGroups:true}); }
catch (e) { drc = {state:'incomplete', error:String(e), last:await eda.pcb_Drc.getDrcResult()}; }
const gerber = await encode(await eda.pcb_ManufactureData.getGerberFile('Breathe'));
const pcbNetlist = await encode(await eda.pcb_ManufactureData.getNetlistFile('Breathe','JLCEDA'));
return {board:board.name, page:page.name, schematic, footprints, bom, netlist, pcbNetlist, erc, drc, gerber};
