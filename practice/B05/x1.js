if(phase==='find'){
    const result={};
    for (let i=0;i<input.queries.length;i+=4) await Promise.all(input.queries.slice(i,i+4).map(async q=>{
        const hits=await eda.lib_Device.search(q,undefined,undefined,undefined,12,1);
        result[q]=hits.map(x=>[x.supplierId,x.manufacturerId,x.footprintName,!!x.model3DUuid]);
    }));
    return result;
}
if(phase==='inspect'){await open(page.uuid);return await parts()}
if(phase==='board'){await open(board.pcb.uuid);return await pcbs()}
const mm=1/.0254;
if(phase==='moveC22Via'){
    if(!input.revC || !input.copyOnly)throw Error('requires isolated Rev C copy');
    await open(board.pcb.uuid);
    const at=(x,y)=>Math.abs(x/mm-37.95)<.002 && Math.abs(-y/mm-24.60)<.002;
    const vias=(await eda.pcb_PrimitiveVia.getAll()).filter(v=>at(v.getState_X(),v.getState_Y()));
    const lines=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>
        at(l.getState_StartX(),l.getState_StartY())||at(l.getState_EndX(),l.getState_EndY()));
    const v=vias[0],l=lines[0];
    if(vias.length!==1||lines.length!==1||[v,l].some(a=>a.getState_Net()!=='VCC_3V3')||
        l.getState_Layer()!==1||!at(l.getState_StartX(),l.getState_StartY())||
        Math.abs(l.getState_EndX()/mm-37.95)>.002||Math.abs(-l.getState_EndY()/mm-24.18)>.002)
        throw Error('C22 fanout differs from Rev C');
    const via=v.getState_PrimitiveId(),line=l.getState_PrimitiveId(),y=-25.10*mm;
    await guard(board.pcb.uuid);
    if(!await eda.pcb_PrimitiveVia.modify(via,{y,holeDiameter:.30*mm,diameter:.52*mm}))throw Error('via');
    if(!await eda.pcb_PrimitiveLine.modify(line,{startY:y}))throw Error('trace');
    for(const z of await eda.pcb_PrimitivePour.getAll()){
        if(!await z.rebuildCopperRegion())throw Error('rebuild');
    }
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save())throw Error('save');
    return {via,line,errors:await eda.pcb_Drc.check(true,false,true)};
}
function contour(m){return eda.pcb_MathPolygon.createPolygon([m,-m,'L',60*mm-m,-m,60*mm-m,-45*mm+m,m,-45*mm+m,m,-m]);}
if(['pour','drc','final'].includes(phase)){
    await open(board.pcb.uuid);
    if(phase==='pour'){
        if((await eda.pcb_PrimitivePour.getAll()).length)throw Error('existing pours');
        if(input.revC){
            const rect=(l,t,r,b)=>eda.pcb_MathPolygon.createPolygon([l*mm,-t*mm,'L',r*mm,-t*mm,r*mm,-b*mm,l*mm,-b*mm,l*mm,-t*mm]);
            for(const layer of [1,2,15,16]){
                if(!await eda.pcb_PrimitiveRegion.create(layer,rect(39.1,23.15,42.1,25.65),[7],'MEMS_NO_POUR_'+layer,1,false))throw Error('MEMS keepout');
            }
            if(!await eda.pcb_PrimitiveFill.create(1,rect(19.95,3.86,22.75,4.54),'USB_5V',0,0,false))throw Error('VBUS fill');
        }
        for(const layer of [15,16,1,2]){
            const net=layer===16?'VCC_3V3':'GND';
            const z=await eda.pcb_PrimitivePour.create(net,layer,contour(10),'solid',false,net+'_'+layer,1,7,false);
            if(!z||!await z.rebuildCopperRegion())throw Error('pour '+layer);
        }
        if(!await eda.pcb_Document.save())throw Error('save');
    }
    const errors=await eda.pcb_Drc.check(true,false,true),fills=[];
    for(const z of await eda.pcb_PrimitivePour.getAll())fills.push([z.getState_Net(),z.getState_Layer(),(await z.getCopperRegion())?.getState_PourFills().length]);
    const result={errors,fills};
    if(phase==='final'){
        result.all=await pcbs();result.detailed=await eda.pcb_Drc.checkDetailed({includeGroups:true});
        const m=eda.pcb_ManufactureData;
        result.files={'pcb.json':await file(await m.getNetlistFile('X1','JLCEDA')),'Gerber.zip':await file(await m.getGerberFile('X1'))};
    }
    return result;
}
if(phase==='model'){
    await open(board.pcb.uuid);
    const obj=await eda.pcb_ManufactureData.get3DFile('BanyuX1','obj',['Component Model'],'Parts',false);
    return {name:obj.name,size:obj.size,files:{'assembly.obj.zip':await file(obj)}};
}
if(phase==='layout'){
    await open(board.pcb.uuid);
    const all=await pcbs();
    if(Object.keys(all).length!==99|| (await eda.pcb_PrimitiveVia.getAllPrimitiveId()).length)throw Error('unexpected baseline');
    if(input.newOutline){
        if(!await eda.pcb_Layer.setTheNumberOfCopperLayers(4))throw Error('4L');
        if(!await eda.pcb_PrimitivePolyline.create('',11,contour(0),4))throw Error('outline');
        for(const [x,y] of input.holes)if(!await eda.pcb_PrimitivePad.create(12,'',x*mm,-y*mm,0,['ELLIPSE',2.2*mm,2.2*mm],'',['ROUND',2.2*mm],0,0,0,false))throw Error('hole');
    }
    for(const [r,[x,y,rotation]] of Object.entries(input.loc)){
        if(!await eda.pcb_PrimitiveComponent.modify(all[r].id,{x:x*mm,y:-y*mm,rotation}))throw Error('place '+r);
    }
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save())throw Error('save');
    return {all:await pcbs(),layers:await eda.pcb_Layer.getAllLayers(),errors:await eda.pcb_Drc.check(true,false,true)};
}
if(phase==='wire'){
    await open(page.uuid);
    const ids={},labels={},seen={};
    const wires=[], flags=[];
    for(const c of await comp.getAll()){
        const r=c.getState_Designator(),id=c.getState_PrimitiveId();
        if(!input.catalog[r])continue;
        const pins=await c.getAllPins();
        const ref=(r==='U8'&&pins.length===3)||(r==='U1'&&pins.length===9)?r+'B':r;
        const x0=ref==='U8B'?635:r==='C30'?790:c.getState_X(),y0=c.getState_Y();
        const dx=x0-c.getState_X();
        if(dx)await comp.modify(id,{x:x0});
        const top=Math.max(...pins.map(p=>p.getState_Y()),y0+5);
        const height=ref==='U8'?y0+38:top+22;
        ids[id]=[ref,x0,height];
        await eda.sch_PrimitiveText.create(x0-2.12*input.catalog[r].label.length,-0+height+14,input.catalog[r].label,0,'#305A70',null,8,false);
        for(const q of pins){
            const num=q.getState_PinNumber(),n=input.expected[r][num];
            if(n===undefined)throw Error('pin '+r+num);
            if(!n){await q.setState_NoConnected(true).done();continue;}
            const x=q.getState_X()+dx,y=q.getState_Y(),ang=q.getState_Rotation();
            const sign=ang===180?-1:1, rail=['VCC_3V3','SYS_5V','USB_5V','EXT_5V','VDDA','VBAT','SD_VCC'].includes(n);
            const g=n==='GND';
            if(ang===90||ang===270){
                if(ref==='SW3'){
                    const xx=x+(num==='1'?-40:40);wires.push([[x,y,x,y-18,xx,y-18],n,[xx,y-18,num==='1'?'LEFT_BOTTOM':'RIGHT_BOTTOM']]);
                }else{
                    const yy=y+(g?-15:15);wires.push([[x,y,x,yy]]);flags.push([g?'Ground':'Power',n,x,yy]);
                }
            }else if((rail||g)&&pins.length<=2){
                const xx=x+sign*15,yy=y+(g?-15:15);
                wires.push([[x,y,xx,y,xx,yy]]);flags.push([g?'Ground':'Power',n,xx,yy]);
            }else{
                const xx=x+sign*(r==='U1'?70:45);
                wires.push([[x,y,xx,y],n,[x+sign*3,y,sign===1?'LEFT_BOTTOM':'RIGHT_BOTTOM']]);
            }
        }
    }
    await guard(page.uuid);
    for(const [x,y,w,h,title] of input.panels){
        await eda.sch_PrimitiveRectangle.create(x,-y,w,h,5,0,'#9AABBB',null,1);
        await eda.sch_PrimitiveText.create(x+15,-y-25,title,0,'#214963',null,12,true);
    }
    await eda.sch_PrimitiveText.create(32,-40,`BANYU   /   X1      ROBOT DATA LOGGER       •       REV ${input.revB?'B':'A'}       /       STM32F405   +   ICM-42688-P`,0,'#154460',null,18,true);
    for(const [pts,n,label] of wires){
        const w=await eda.sch_PrimitiveWire.create(pts,n);if(!w)throw Error('wire '+n);
        if(label)labels[w.getState_PrimitiveId()]=label;
    }
    for(const [kind,n,x,y] of flags)if(!await comp.createNetFlag(kind,n,x,y))throw Error('flag '+n);
    await saveSch();return {ids,labels};
}
if(phase==='check'){
    await open(page.uuid);await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000});
    const m=eda.sch_ManufactureData;
    return {erc:await eda.sch_Drc.check(true,false,true),files:{'sheet.png':await file(await m.getPngFile('X1',{width:6144})),
        'sch.json':await file(await m.getNetlistFile('X1','JLCEDA')),'BOM.csv':await file(await m.getBomFile('X1','csv'))}};
}
if(phase==='units'){
    await open(page.uuid);
    const a=await parts();
    for(const [ref,id,name,x,y] of [['U1','C15742','STM32F405RGT6.2',1610,-900],['U8','C398356','TLV9062IDGKR.2',635,-1340]]){
        if(a[ref+'B'])throw Error('duplicate subunit');
        const device=(await eda.lib_Device.search(id,undefined,undefined,undefined,12,1)).find(t=>t.supplierId===id);
        const c=await comp.create(device,x,y,name,0,false,true,true);
        if(!c||!await comp.modify(c.getState_PrimitiveId(),{designator:ref}))throw Error(ref);
    }
    await saveSch();return await parts();
}
if(phase==='place'){
    await open(page.uuid);
    const seen=await parts(), devices={};
    const ids=[...new Set(Object.values(input.catalog).map(d=>d.code))];
    for(let i=0;i<ids.length;i+=4)await Promise.all(ids.slice(i,i+4).map(async id=>{
        const query={C4211:'0603WAF3001T5E',C1589:'CL10B103KB8NNNC',C1621:'CL10B472KB8NNNC',C23153:'0603WAF3902T5E'}[id]||id;
        const hits=await eda.lib_Device.search(query,undefined,undefined,undefined,15,1);
        devices[id]=hits.find(x=>x.supplierId===id&&x.manufacturerId&&x.model3DUuid);
        if(!devices[id])throw Error('no device '+id);
    }));
    const picks={};
    for(const [r,d] of Object.entries(input.catalog)){
        const item=devices[d.code];
        picks[r]=[d.code,item.manufacturerId,item.footprintName,item.model3DUuid];
        if(seen[r])continue;
        await guard(page.uuid);
        const c=await comp.create(item,...d.xy,undefined,0,false,true,true);
        if(!c||!await comp.modify(c.getState_PrimitiveId(),{designator:r}))throw Error('place '+r);
    }
    await saveSch();return {picks,parts:await parts()};
}
