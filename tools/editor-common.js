const {pid,phase}=input;
const p=await eda.dmt_Project.getCurrentProjectInfo();
if(p?.uuid!==pid) throw Error('project mismatch');
if(phase==='init'){
    const existing=await eda.dmt_Board.getAllBoardsInfo();
    if(existing.length===1) return existing;
    const name=await eda.dmt_Board.createBoard();
    if(!name) throw Error('createBoard');
    await eda.dmt_Project.waitForReady(pid,10000);
    const b=await eda.dmt_Board.getBoardInfo(name);
    if(!b?.schematic?.page?.length && b?.schematic?.uuid){
        await eda.dmt_Schematic.createSchematicPage(b.schematic.uuid);
        await eda.dmt_Project.waitForReady(pid,10000);
    }
    return await eda.dmt_Board.getAllBoardsInfo();
}
const [board]=await eda.dmt_Board.getAllBoardsInfo();
const page=board.schematic.page[0];
async function open(uuid){
    const tab=await eda.dmt_EditorControl.openDocument(uuid);
    if(!tab||!await eda.dmt_EditorControl.waitForDocumentReady(tab,30000)) throw Error('not ready');
    await guard(uuid);
}
async function guard(uuid){
    const doc=await eda.dmt_SelectControl.getCurrentDocumentInfo();
    if(doc?.uuid!==uuid||doc.parentProjectUuid!==pid) throw Error('wrong document');
}
async function saveSch(){
    await guard(page.uuid);
    if(!(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000})).ok) throw Error('sync');
    if(!await eda.sch_Document.save()) throw Error('save');
    if(!(await eda.sch_SourceDocument.waitForPersistReady({projectId:pid,timeoutMs:30000})).ok) throw Error('persist');
}
const comp=eda.sch_PrimitiveComponent;
async function parts(){
    const all={};
    for(const c of await comp.getAll()){
        const ref=c.getState_Designator();
        if(!ref) continue;
        const pins=await c.getAllPins();
        all[input.splitUnits && all[ref] ? ref+'B' : ref]={id:c.getState_PrimitiveId(),x:c.getState_X(),y:c.getState_Y(),mpn:c.getState_ManufacturerId(),
            pins:pins.map(q=>[q.getState_PinNumber(),q.getState_PinName(),q.getState_X(),q.getState_Y(),q.getState_Rotation()])};
    }
    return all;
}
async function pcbs(){
    const all={};
    for(const c of await eda.pcb_PrimitiveComponent.getAll()){
        const id=c.getState_PrimitiveId(), ref=c.getState_Designator();
        const pads=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
        all[ref]={id,x:c.getState_X(),y:c.getState_Y(),a:c.getState_Rotation(),model:c.getState_Model3D()?.uuid,
            code:c.getState_SupplierId(),footprint:c.getState_Footprint()?.name,
            pads:pads.map(t=>[t.getState_PadNumber(),t.getState_Net(),t.getState_X(),t.getState_Y(),t.getState_Rotation(),t.getState_Pad(),t.getState_Hole()])};
    }
    return all;
}
if(phase==='sync'){
    await open(board.pcb.uuid);
    if((await eda.pcb_PrimitiveComponent.getAll()).length) throw Error('PCB not empty');
    if(!await eda.pcb_Document.importChanges(board.schematic.uuid,true)) throw Error('sync PCB');
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save()) throw Error('save PCB');
    return await pcbs();
}
async function file(f){
    if(!f?.size)throw Error('empty export');
    return new Promise((res,rej)=>{const r=new FileReader();r.onload=()=>res({size:f.size,base64:r.result.split(',')[1]});r.onerror=rej;r.readAsDataURL(f);});
}
