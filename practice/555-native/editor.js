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
        all[ref]={id:c.getState_PrimitiveId(),x:c.getState_X(),y:c.getState_Y(),mpn:c.getState_ManufacturerId(),
            pins:pins.map(q=>[q.getState_PinNumber(),q.getState_PinName(),q.getState_X(),q.getState_Y(),q.getState_Rotation()])};
    }
    return all;
}
if(phase==='place'){
    await open(page.uuid);
    if(Object.keys(await parts()).length) throw Error('not empty');
    const ids=[...new Set(Object.values(input.catalog).map(d=>d.code))];
    const devices=[];
    for(const id of ids) devices.push(...await eda.lib_Device.search(id,undefined,undefined,undefined,8,1));
    const picks={};
    for(const [r,d] of Object.entries(input.catalog)){
        const hit=devices.find(x=>x.supplierId===d.code && x.manufacturerId===d.mpn);
        if(!hit || !hit.model3DUuid) throw Error(r+' missing '+JSON.stringify(devices.filter(x=>x.supplierId===d.code).map(x=>x.manufacturerId)));
        picks[r]={device:hit.uuid,footprint:hit.footprintName,model:hit.model3DUuid};
    }
    await guard(page.uuid);
    for(const [r,d] of Object.entries(input.catalog)){
        const device=devices.find(x=>x.uuid===picks[r].device);
        const c=await comp.create(device,...d.xy,undefined,d.angle,false,true,true);
        if(!c || !await comp.modify(c.getState_PrimitiveId(),{designator:r,mirror:r==='U2'})) throw Error('create '+r);
    }
    await saveSch();
    return {picks,parts:await parts()};
}
if(phase==='wire'){
    await open(page.uuid);
    if((await eda.sch_PrimitiveWire.getAll()).length) throw Error('not empty');
    for(const c of await comp.getAll()){
        const r=c.getState_Designator();
        if(!input.expected[r])continue;
        for(const q of await c.getAllPins()){
            const n=input.expected[r][q.getState_PinNumber()];
            if(n===undefined)throw Error('unexpected pin '+r);
            if(n==='')await q.setState_NoConnected(true).done();
        }
    }
    for(const [x,y,w,h,title] of input.panels){
        await eda.sch_PrimitiveRectangle.create(x,-y,w,h,5,0,'#9AABBB',null,1);
        await eda.sch_PrimitiveText.create(x+15,-y-24,title,0,'#214963',null,9,true);
    }
    const labels=new Set(input.signs.filter(s=>s.kind==='label').map(s=>s.name));
    for(const [name,pts] of input.wires){
        if(!await eda.sch_PrimitiveWire.create(pts.map((n,i)=>i%2?-n:n),labels.delete(name)?name:undefined))throw Error('wire '+name);
    }
    for(const {name,kind,x,y} of input.signs){
        let s;
        if(kind==='label')continue;
        else if(kind==='Ground'||kind==='Power')s=await comp.createNetFlag(kind,name,x,-y);
        else s=await comp.createNetPort(kind,name,x,-y,0);
        if(!s)throw Error('marker '+name);
    }
    const attrs=eda.sch_PrimitiveAttribute;
    for(const attr of await attrs.getAll()){
        if(attr.getState_Key()!=='NET')continue;
        const sign=input.signs.find(s=>s.kind==='label' && s.name===attr.getState_Value());
        if(sign) await attrs.modify(attr.getState_PrimitiveId(),{x:sign.x,y:-sign.y,rotation:0,fontSize:6});
    }
    await saveSch();
    return await parts();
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
if(phase==='layout'){
    await open(board.pcb.uuid);
    const all=await pcbs();
    if(Object.keys(all).length!==21||(await eda.pcb_PrimitivePolyline.getAllPrimitiveId('',11)).length) throw Error('layout baseline');
    const polygon=eda.pcb_MathPolygon.createPolygon(input.outline);
    if(!await eda.pcb_PrimitivePolyline.create('',11,polygon,5))throw Error('outline');
    for(const [r,[x,y,rotation]] of Object.entries(input.loc)){
        const id=all[r].id;
        if(!await eda.pcb_PrimitiveComponent.modify(id,{x:x/.0254,y:-y/.0254,rotation})) throw Error('place '+r);
    }
    await guard(board.pcb.uuid);
    await positionRefs(all,input.text);
    for(const [s,x,y] of input.legends) if(!await eda.pcb_PrimitiveString.create(3,x/.0254,-y/.0254,s,'default',34,6,5,0,false,0,false,false))throw Error('legend');
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save()) throw Error('PCB save');
    return {all:await pcbs(),errors:await eda.pcb_Drc.check(true,false,true)};
}
async function positionRefs(all,text){
    const attr=eda.pcb_PrimitiveAttribute;
    for(const [r,[x,y]] of Object.entries(text)){
        for(const a of await attr.getAll(all[r].id)){
            const key=a.getState_Key();
            if(key==='Designator')await attr.modify(a.getState_PrimitiveId(),{x:x/.0254,y:-y/.0254,rotation:0,layer:3,alignMode:5,fontSize:30,lineWidth:5,valueVisible:true});
            else if(a.getState_ValueVisible())await attr.modify(a.getState_PrimitiveId(),{valueVisible:false,keyVisible:false});
        }
    }
}
if(phase==='relabel'){
    await open(board.pcb.uuid);
    const all=await pcbs();
    if(Object.keys(all).length!==21 || (await eda.pcb_PrimitivePour.getAll()).length)throw Error('expected unrouted board');
    await positionRefs(all,input.text);
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save()) throw Error('PCB save');
    return {saved:true};
}
async function file(f){
    if(!f?.size)throw Error('empty export');
    return new Promise((res,rej)=>{const r=new FileReader();r.onload=()=>res({size:f.size,base64:r.result.split(',')[1]});r.onerror=rej;r.readAsDataURL(f);});
}
if(phase==='route'||phase==='final'){
    await open(board.pcb.uuid);
    if(phase==='route'){
        if((await eda.pcb_PrimitivePour.getAll()).length || (await eda.pcb_PrimitiveVia.getAllPrimitiveId()).length)throw Error('already routed');
        for(const [r,d] of Object.entries(await pcbs())){
            if(!d.model || d.code!==input.catalog[r].code) throw Error('model or part mismatch '+r);
            for(const [n,net] of d.pads)if(n&&input.expected[r][n]!==net) throw Error('pin mismatch '+r+n);
        }
        await guard(board.pcb.uuid);
        for(const a of input.lines)if(!await eda.pcb_PrimitiveLine.create(...a))throw Error('line '+a);
        for(const [n,x,y] of input.vias)if(!await eda.pcb_PrimitiveVia.create(n,x/.0254,-y/.0254,.35/.0254,.7/.0254))throw Error('via');
        await guard(board.pcb.uuid);
        for(const layer of [1,2]){
            const zone=await eda.pcb_PrimitivePour.create('GND',layer,eda.pcb_MathPolygon.createPolygon(input.pour),'solid',false,'GND_'+layer,1,10,false);
            if(!zone||!await zone.rebuildCopperRegion())throw Error('pour');
        }
        if(!await eda.pcb_Document.save())throw Error('save');
    }
    const errors=await eda.pcb_Drc.check(true,false,true);
    const fills=[];
    for(const z of await eda.pcb_PrimitivePour.getAll())fills.push([z.getState_Net(),z.getState_Layer(),z.getState_PourFillMethod(),z.getState_PreserveSilos(),(await z.getCopperRegion())?.getState_PourFills().length]);
    const result={errors,fills,all:await pcbs()};
    if(phase==='final'){
        result.detailed=await eda.pcb_Drc.checkDetailed({includeGroups:true});
        const m=eda.pcb_ManufactureData;
        result.files={'pcb.json':await file(await m.getNetlistFile('555','JLCEDA')),'Gerber.zip':await file(await m.getGerberFile('555'))};
    }
    return result;
}
if(phase==='model'){
    await open(board.pcb.uuid);
    const obj=await eda.pcb_ManufactureData.get3DFile('Banyu555','obj',['Component Model'],'Parts',false);
    if(!obj?.size)throw Error('missing OBJ');
    return {name:obj.name,size:obj.size,files:{'assembly.obj.zip':await file(obj)}};
}
if(phase==='assembly'){
    await open(board.pcb.uuid);
    if((await eda.pcb_PrimitivePolyline.getAllPrimitiveId('',9)).length)throw Error('existing assembly');
    for(const [r,x,y,w,h] of input.assembly){
        const poly=eda.pcb_MathPolygon.createPolygon([x-w,y-h,'L',x+w,y-h,x+w,y+h,x-w,y+h,x-w,y-h]);
        if(!await eda.pcb_PrimitivePolyline.create('',9,poly,3))throw Error('assembly outline '+r);
        const size=Math.min(25,h*1.25,w*1.35/r.length);
        if(!await eda.pcb_PrimitiveString.create(9,x,y,r,'default',size,size*.14,5,0,false,0,false,false))throw Error('assembly label');
    }
    await guard(board.pcb.uuid);
    return {saved:await eda.pcb_Document.save()};
}
if(phase==='check'){
    await open(page.uuid);
    await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000});
    const m=eda.sch_ManufactureData;
    return {erc:await eda.sch_Drc.check(true,false,true),files:{
        'sheet.png':await file(await m.getPngFile('555',{width:4096})),
        'sch.json':await file(await m.getNetlistFile('555','JLCEDA')),
        'BOM.csv':await file(await m.getBomFile('555','csv'))}};
}
