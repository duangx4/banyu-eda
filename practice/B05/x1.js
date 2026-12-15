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
if(['routeSDIO','routeCritical','routeJunctions','groundVias','maskVias','clockBend','powerBends'].includes(phase)){
    if(!input.revC||!input.copyOnly)throw Error('requires isolated Rev C copy');
    await open(board.pcb.uuid);
    const critical=phase==='routeCritical';
    const junctions=phase==='routeJunctions';
    const ground=phase==='groundVias';
    const mask=phase==='maskVias';
    const bend=phase==='clockBend';
    const power=phase==='powerBends';
    if(power){
        const widths=rows=>rows.map(([net,,,,,,w])=>net+'@'+w).sort().join(',');
        if(input.oldVias.length||input.newVias.length||
            widths(input.remove)!=='USB_5V@0.16,USB_5V@0.16,USB_5V@0.3,USB_5V@0.3,USB_5V@0.3,VCC_3V3@0.17,VCC_3V3@0.17'||
            widths(input.add)!=='USB_5V@0.3,USB_5V@0.3,USB_5V@0.3,USB_5V@0.3,VCC_3V3@0.17,VCC_3V3@0.17')
            throw Error('expected X1 C.11 power edits');
    }
    if(bend&&(input.remove.length!==4||input.add.length!==2||input.oldVias.length||input.newVias.length||
        [...input.remove,...input.add].some(row=>row[6]!==.14)))throw Error('expected X1 C.10 clock edit');
    if(mask&&(input.remove.length!==1||input.add.length!==2||[input.oldVias,input.newVias].some(rows=>
        rows.length!==4||rows.filter(([n])=>n==='GND').length!==3)))throw Error('expected X1 C.9 via edits');
    if(ground&&(input.remove.length!==2||input.add.length!==6||input.oldVias.length!==2||input.newVias.length!==3))
        throw Error('expected X1 C.8 return and clock edits');
    const allowed=new Set(power?['USB_5V','VCC_3V3']:junctions?['ADC_B','SD_D3']:critical?{can:['CAN_H','CAN_L','TERM'],buck:['SYS_5V','VCC_3V3','GND'],
        crystal:['HSE_OUT','GND']}[input.operation]:(ground||bend)?['IMU_SCK']:mask?['VCC_3V3']:['SD_D0','SD_D2','SD_D3','SD_CK']);
    const near=(a,b)=>Math.abs(a/mm-b)<.0001;
    const line=eda.pcb_PrimitiveLine,via=eda.pcb_PrimitiveVia;
    const lines=await line.getAll(),vias=await via.getAll();
    const one=matches=>{
        if(matches.length!==1)throw Error('expected exactly one matching primitive, found '+matches.length);
        return matches[0].getState_PrimitiveId();
    };
    for(const [net,layer] of [...input.remove,...input.add]){
        const layers=ground?[2]:(mask||bend||power)?[1]:junctions?(net==='ADC_B'?[1,2,16]:[2]):[1,2];
        if(!allowed.has(net)||!layers.includes(layer))throw Error('unexpected trace');
    }
    const viaNets=mask?new Set(['GND','VCC_3V3']):ground?new Set(['GND']):junctions?new Set(['ADC_B']):critical?allowed:new Set(['SD_D0','SD_CK']);
    for(const row of [...input.oldVias,...input.newVias]){
        if(!viaNets.has(row[0]))throw Error('unexpected via');
        if(row.length!==3)throw Error('unexpected via size');
    }
    const removeLines=input.remove.map(([n,l,x,y,a,b,w])=>one(lines.filter(t=>
        t.getState_Net()===n&&t.getState_Layer()===l&&near(t.getState_StartX(),x)&&
        near(t.getState_StartY(),-y)&&near(t.getState_EndX(),a)&&near(t.getState_EndY(),-b)&&
        near(t.getState_LineWidth(),w))));
    // 4.1.128 exposes these existing via sizes in mil to one decimal place.
    const viaSize=(mil,nominal,observed)=>near(mil,nominal)||Math.abs(mil-observed)<.0001;
    const removeVias=input.oldVias.map(([n,x,y])=>one(vias.filter(v=>
        v.getState_Net()===n&&near(v.getState_X(),x)&&near(v.getState_Y(),-y)&&
        viaSize(v.getState_Diameter(),.52,20.4)&&viaSize(v.getState_HoleDiameter(),.30,11.8))));
    if(junctions||ground||mask||bend||power){
        const errors=await eda.pcb_Drc.check(true,false,true);
        if(errors.length)throw Error('baseline DRC');
        if(new Set(removeLines).size!==removeLines.length||new Set(removeVias).size!==removeVias.length)
            throw Error('duplicate removal');
    }
    await guard(board.pcb.uuid);
    if(!await line.delete(removeLines)||(removeVias.length&&!await via.delete(removeVias)))throw Error('remove copper');
    if(critical){
        const parts=eda.pcb_PrimitiveComponent;
        const all=await parts.getAll();
        for(const [ref,[x,y,rotation]] of Object.entries(input.moves)){
            if(!['R29','C4','C5','C15'].includes(ref))throw Error('unexpected movement '+ref);
            const id=one(all.filter(c=>c.getState_Designator()===ref));
            await guard(board.pcb.uuid);
            if(!await parts.modify(id,{x:x*mm,y:-y*mm,rotation}))throw Error('move '+ref);
            const pins=await parts.getAllPinsByPrimitiveId(id);
            if(pins.length!==2||pins.some(p=>input.padNets[ref][p.getState_PadNumber()]!==p.getState_Net()))
                throw Error('pad map changed '+ref);
        }
    }
    await guard(board.pcb.uuid);
    for(const [n,x,y] of input.newVias){
        if(!await via.create(n,x*mm,-y*mm,.30*mm,.52*mm))throw Error('create via '+n);
    }
    for(const [n,l,x,y,a,b,w] of input.add){
        if(!await line.create(n,l,x*mm,-y*mm,a*mm,-b*mm,w*mm,false))throw Error('create line '+n);
    }
    await guard(board.pcb.uuid);
    for(const z of await eda.pcb_PrimitivePour.getAll())if(!await z.rebuildCopperRegion())throw Error('rebuild');
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save())throw Error('save copper');
    return {project:pid,pcb:board.pcb.uuid,removeLines,removeVias,errors:await eda.pcb_Drc.check(true,false,true)};
}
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
if(phase==='movePowerBypass'){
    if(!input.revC||!input.copyOnly)throw Error('requires isolated Rev C copy');
    await open(board.pcb.uuid);
    const all=await eda.pcb_PrimitiveComponent.getAll();
    const byRef=Object.fromEntries(all.map(c=>[c.getState_Designator(),c]));
    for(const ref of ['C1','C2','U3','C3','U4'])if(!byRef[ref])throw Error('missing '+ref);
    const c1=byRef.C1,c2=byRef.C2,u3=byRef.U3,c3=byRef.C3,u4=byRef.U4;
    const mm=1/.0254;
    const close=(a,b,t=.03)=>Math.abs(a-b)<t;
    if(!close(c1.getState_X()/mm,32.7)||!close(-c1.getState_Y()/mm,2.0)||c1.getState_Rotation()!==90)
        throw Error('C1 is not at the frozen C.1 position');
    if(!close(c2.getState_X()/mm,18.5)||!close(-c2.getState_Y()/mm,1.6)||c2.getState_Rotation()!==0)
        throw Error('C2 is not at the frozen C.1 position');
    const specs=[
        ['USB_5V',[1143.7008,-177.1654],[1214.5669,-106.2992]],
        ['USB_5V',[1214.5669,-106.2992],[1287.4016,-106.2992]],
        ['EXT_5V',[720.4724,-141.7323],[700.7874,-122.0472]],
        ['EXT_5V',[700.7874,-122.0472],[700.7874,-62.9921]],
    ];
    const same=(l,a,b)=>{
        const match=(x,y,p)=>Math.abs(x-p[0])<.25&&Math.abs(y-p[1])<.25;
        return (match(l.getState_StartX(),l.getState_StartY(),a)&&match(l.getState_EndX(),l.getState_EndY(),b))||
               (match(l.getState_StartX(),l.getState_StartY(),b)&&match(l.getState_EndX(),l.getState_EndY(),a));
    };
    const removed=[];
    for(const [net,a,b] of specs){
        const matches=(await eda.pcb_PrimitiveLine.getAll(net,1)).filter(l=>same(l,a,b));
        if(matches.length!==1)throw Error('expected one obsolete '+net+' line, found '+matches.length);
        removed.push(matches[0]);
    }
    await guard(board.pcb.uuid);
    if(!await eda.pcb_PrimitiveLine.delete(removed.map(l=>l.getState_PrimitiveId())))throw Error('delete obsolete cap tails');
    for(const [ref,x,y,rotation] of [['C1',18.8,2.0,90],['C2',19.55,7.55,270]]){
        const c=ref==='C1'?c1:c2;
        if(!await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(),{x:x*mm,y:-y*mm,rotation}))throw Error('move '+ref);
    }
    const pads=async c=>{
        const rows=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
        const out={};
        for(const p of rows){
            const n=p.getState_PadNumber();
            if(out[n])throw Error('duplicate pad '+c.getState_Designator()+'.'+n);
            out[n]={net:p.getState_Net(),x:p.getState_X(),y:p.getState_Y()};
        }
        return out;
    };
    const p1=await pads(c1),p2=await pads(c2),pu=await pads(u3);
    if(p1['1']?.net!=='USB_5V'||p1['2']?.net!=='GND'||p2['1']?.net!=='EXT_5V'||p2['2']?.net!=='GND')
        throw Error('input capacitor pad nets changed');
    if(pu['6']?.net!=='USB_5V'||pu['3']?.net!=='EXT_5V')throw Error('TPS2116 input pad nets changed');
    const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y)/mm;
    const d1=distance(p1['1'],pu['6']),d2=distance(p2['1'],pu['3']);
    const g1=Math.hypot(p1['2'].x-19.45*mm,p1['2'].y+1.8*mm)/mm;
    const g2=Math.hypot(p2['2'].x-20.35*mm,p2['2'].y+8.25*mm)/mm;
    if(d1>2.5||d2>1.6||g1>1.0||g2>1.0)throw Error(JSON.stringify({d1,d2,g1,g2}));
    const escape={x:pu['6'].x,y:-4.1*mm};
    const turn={x:19.0*mm,y:-4.1*mm};
    const above={x:19.0*mm,y:p1['1'].y};
    const la=await eda.pcb_PrimitiveLine.create('USB_5V',1,pu['6'].x,pu['6'].y,escape.x,escape.y,.16*mm,false);
    const lb=await eda.pcb_PrimitiveLine.create('USB_5V',1,escape.x,escape.y,turn.x,turn.y,.16*mm,false);
    const lc1=await eda.pcb_PrimitiveLine.create('USB_5V',1,turn.x,turn.y,above.x,above.y,.30*mm,false);
    const ld1=await eda.pcb_PrimitiveLine.create('USB_5V',1,above.x,above.y,p1['1'].x,p1['1'].y,.30*mm,false);
    if(!la||!lb||!lc1||!ld1)throw Error('create C1 input branch');
    const tap={x:19.05*mm,y:-6.8*mm};
    const extAtTap=(await eda.pcb_PrimitiveLine.getAll('EXT_5V',1)).some(l=>
        Math.hypot(l.getState_StartX()-tap.x,l.getState_StartY()-tap.y)<.25||
        Math.hypot(l.getState_EndX()-tap.x,l.getState_EndY()-tap.y)<.25);
    if(!extAtTap)throw Error('EXT_5V branch point moved');
    const lc=await eda.pcb_PrimitiveLine.create('EXT_5V',1,tap.x,tap.y,p2['1'].x,p2['1'].y,.30*mm,false);
    if(!lc)throw Error('create C2 input branch');
    const v1=await eda.pcb_PrimitiveVia.create('GND',19.45*mm,-1.8*mm,.30*mm,.52*mm);
    const v2=await eda.pcb_PrimitiveVia.create('GND',20.35*mm,-8.25*mm,.30*mm,.52*mm);
    if(!v1||!v2)throw Error('create local GND vias');
    for(const z of await eda.pcb_PrimitivePour.getAll())if(!await z.rebuildCopperRegion())throw Error('rebuild GND/copper pours');
    await guard(board.pcb.uuid);
    if(!await eda.pcb_Document.save())throw Error('save PCB');
    const errors=await eda.pcb_Drc.check(true,false,true);
    return {removedLines:removed.map(l=>({net:l.getState_Net(),id:l.getState_PrimitiveId()})),
        addedLines:[la,lb,lc1,ld1,lc].map((l,i)=>({id:l.getState_PrimitiveId(),net:l.getState_Net(),widthMm:[.16,.16,.30,.30,.30][i]})),
        addedVias:[v1,v2].map(v=>({id:v.getState_PrimitiveId(),net:v.getState_Net(),x:v.getState_X(),y:v.getState_Y(),hole:v.getState_HoleDiameter(),diameter:v.getState_Diameter()})),
        pads:{C1:p1,C2:p2,U3:{'3':pu['3'],'6':pu['6']}},distancesMm:{C1_to_U3_6:d1,C2_to_U3_3:d2,C1_GND_to_localVia:g1,C2_GND_to_localVia:g2},errors};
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
