// The host opens one new folder project. Each pass checks the pairing again.
const {catalog, expected} = input;
if (board.pcb.uuid !== input.pcbId || page.uuid !== input.sheetId ||
    (await eda.dmt_Board.getAllBoardsInfo()).length !== 1 || board.schematic.page.length !== 1)
    throw Error('project pairing changed');
async function devices(ids) {
    const out = {};
    for (let i=0; i<ids.length; i+=4) await Promise.all(ids.slice(i,i+4).map(async key => {
        out[key] = await eda.lib_Device.search(key,undefined,undefined,undefined,30,1);
    }));
    return out;
}
if (phase === 'readDraft') {
    await open(page.uuid);
    const symbols = await parts();
    await open(board.pcb.uuid);
    return {symbols, pcb:await pcbs()};
}
if (phase === 'search') {
    const hits = await devices(input.queries);
    return Object.fromEntries(Object.entries(hits).map(([key, rows]) => [key, rows.map(d =>
        [d.supplierId,d.manufacturerId,d.footprintName,!!d.model3DUuid,d.manufacturer]) ]));
}
if (phase === 'devices') {
    await open(page.uuid);
    if (Object.keys(await parts()).length || (await eda.sch_PrimitiveWire.getAll()).length)
        throw Error('expected blank schematic');
    // A new page can inherit an A4 template. BoardKit draws its own section frames.
    const frames = await comp.getAll('sheet',false);
    if (frames.length) {
        if (frames.length !== 1 || frames[0].getState_ComponentType() !== 'sheet' || frames[0].getState_Designator())
            throw Error('unexpected drawing on blank schematic');
        await guard(page.uuid);
        if (!await comp.delete(frames[0].getState_PrimitiveId()) || (await comp.getAll('sheet',false)).length)
            throw Error('failed to clear default page frame');
    }
    const library = await devices([...new Set(Object.values(catalog).map(d => d.query))]);
    const picks = {};
    for (const [ref, d] of Object.entries(catalog)) {
        const hit = library[d.query].find(t => t.supplierId === d.code && t.manufacturerId === d.mpn &&
            t.footprintName === d.footprint && (!d.maker || t.manufacturer === d.maker) &&
            (t.model3DUuid || input.inspectLibraryOnly === true));
        if (!hit) throw Error('device, model or footprint mismatch '+ref+' '+d.code);
        picks[ref] = [hit.supplierId,hit.manufacturerId,hit.footprintName,hit.model3DUuid];
        await guard(page.uuid);
        const c = await comp.create(hit,d.x,-d.y,undefined,0,false,true,true);
        if (!c) throw Error('place '+ref);
        const [pin] = await c.getAllPins();
        const delta = n => Math.round(n/5)*5-n;
        const x = c.getState_X()+delta(pin.getState_X()), y = c.getState_Y()+delta(pin.getState_Y());
        if (!await comp.modify(c.getState_PrimitiveId(),{designator:ref,x,y})) throw Error('align '+ref);
    }
    await saveSch();
    return {picks, parts:await parts(), removedTemplates:frames.length};
}
if (phase === 'wire') {
    await open(page.uuid);
    if ((await eda.sch_PrimitiveWire.getAll()).length) throw Error('schematic already wired');
    const labels = {}, ids = {};
    for (const c of await comp.getAll()) {
        const ref = c.getState_Designator();
        if (!ref) continue;
        const pins = await c.getAllPins();
        const top = Math.max(...pins.map(q => q.getState_Y()),c.getState_Y()+5);
        const y = top + (pins.length > 8 ? 36 : 25);
        ids[c.getState_PrimitiveId()] = [ref,c.getState_X(),y];
        const label = catalog[ref].label;
        await eda.sch_PrimitiveText.create(c.getState_X()-2.35*label.length,y+16,label,0,'#245971',null,8,true);
        await guard(page.uuid);
        for (const q of pins) {
            const num = q.getState_PinNumber(), net = expected[ref][num];
            if (net === undefined) throw Error('unassigned pin '+ref+'.'+num);
            if (!net) { await q.setState_NoConnected(true).done(); continue; }
            const x=q.getState_X(), py=q.getState_Y(), a=(q.getState_Rotation()+360)%360;
            const dx = a===0 ? 1 : a===180 ? -1 : 0;
            const dy = a===90 ? 1 : a===270 ? -1 : 0;
            if (!dx && !dy) throw Error('unsupported symbol orientation '+ref);
            const len = Math.max(35,5*net.length+10);
            const pts = dx ? [x,py,x+dx*len,py] : [x,py,x,py+dy*15,x+len,py+dy*15];
            const wire = await eda.sch_PrimitiveWire.create(pts,net);
            if (!wire) throw Error('wire '+ref+'.'+num);
            labels[wire.getState_PrimitiveId()] = [x+(dx||1)*3,py+dy*15+1,dx<0?'RIGHT_BOTTOM':'LEFT_BOTTOM'];
        }
    }
    for (const [x,y,w,h,title] of input.panels) {
        await eda.sch_PrimitiveRectangle.create(x,-y,w,h,4,0,'#86A7B6',null,1);
        await eda.sch_PrimitiveText.create(x+16,-y-27,title,0,'#10685F',null,12,true);
    }
    await eda.sch_PrimitiveText.create(30,-42,input.title,0,'#16364B',null,18,true);
    await saveSch();
    return {ids,labels};
}
const mm = 1/.0254;
function rect([x,y,w,h]) {
    return eda.pcb_MathPolygon.createPolygon([x*mm,-y*mm,'L',(x+w)*mm,-y*mm,(x+w)*mm,-(y+h)*mm,
        x*mm,-(y+h)*mm,x*mm,-y*mm]);
}
if (phase === 'placeboard') {
    await open(board.pcb.uuid);
    const all = await pcbs();
    if (Object.keys(all).length !== Object.keys(input.loc).length ||
        (await eda.pcb_PrimitivePolyline.getAllPrimitiveId('',11)).length ||
        (await eda.pcb_PrimitiveVia.getAllPrimitiveId()).length) throw Error('expected new layout');
    if (!await eda.pcb_PrimitivePolyline.create('',11,rect([0,0,...input.size]),4)) throw Error('outline');
    for (const [i,box] of input.keepouts.entries()) for (const layer of [1,2]) {
        if (!await eda.pcb_PrimitiveRegion.create(layer,rect(box),[2,5,6,7],`KEEP_${i}_${layer}`,1,false))
            throw Error('keepout');
    }
    for (const [ref,[x,y,rotation]] of Object.entries(input.loc)) {
        await guard(board.pcb.uuid);
        if (!await eda.pcb_PrimitiveComponent.modify(all[ref].id,{x:x*mm,y:-y*mm,rotation})) throw Error(ref);
        const attrs = eda.pcb_PrimitiveAttribute;
        for (const a of await attrs.getAll(all[ref].id)) {
            const pos = a.getState_Key()==='Designator' && input.refs[ref];
            const style = pos ? {x:pos[0]*mm,y:-pos[1]*mm,rotation:pos[2]||0,alignMode:5,layer:3,
                                   fontSize:27,lineWidth:5,valueVisible:true,keyVisible:false}
                              : {valueVisible:false,keyVisible:false};
            if (!await attrs.modify(a.getState_PrimitiveId(),style)) throw Error('reference '+ref);
        }
    }
    for (const [text,x,y,size=32,a=0] of input.legends)
        if (!await eda.pcb_PrimitiveString.create(3,x*mm,-y*mm,text,'default',size,5,5,a,false,0,false,false))
            throw Error('legend '+text);
    await guard(board.pcb.uuid);
    if (!await eda.pcb_Document.save()) throw Error('save placement');
    return {all:await pcbs(), errors:await eda.pcb_Drc.check(true,false,true)};
}
if (phase === 'inlet') {
    await open(board.pcb.uuid);
    const all = await pcbs(), part = all.J1;
    const {id, old, target, labels, refAt, remove, add} = input.change;
    const line = eda.pcb_PrimitiveLine, text = eda.pcb_PrimitiveString;
    const at = (x,y,point) => Math.hypot(x/mm-point[0],-y/mm-point[1]) < .00001;
    if (!part || part.id !== id || part.a !== 0 || !at(part.x,part.y,old) ||
        (await eda.pcb_Drc.check(true,false,true)).length) throw Error('inlet baseline');
    const existing = (await line.getAll()).filter(l => l.getState_Net()==='V12');
    const gone = existing.filter(l => remove.includes(l.getState_PrimitiveId()));
    if (!gone.length || gone.length!==remove.length || gone.some(l=>l.getState_PrimitiveLock()) ||
        !add.length || add.some(([net,layer])=>net!=='V12' || layer!==1)) throw Error('input copper mismatch');
    const legends = await text.getAll(3);
    for (const mark of labels) {
        const hit = legends.filter(t=>t.getState_PrimitiveId()===mark.id && t.getState_Text()===mark.text);
        if (hit.length!==1 || hit[0].getState_PrimitiveLock() ||
            !at(hit[0].getState_X(),hit[0].getState_Y(),mark.before)) throw Error('input legend mismatch');
    }
    await guard(board.pcb.uuid);
    if (!await line.delete(remove)) throw Error('remove V12 branch');
    if (!await eda.pcb_PrimitiveComponent.modify(id,{x:target[0]*mm,y:-target[1]*mm})) throw Error('move J1');
    await guard(board.pcb.uuid);
    const attrs = eda.pcb_PrimitiveAttribute;
    const refs = (await attrs.getAll(id)).filter(a=>a.getState_Key()==='Designator');
    if (refs.length!==1 || !await attrs.modify(refs[0].getState_PrimitiveId(),{x:refAt[0]*mm,y:-refAt[1]*mm}))
        throw Error('J1 reference');
    for (const mark of labels)
        if (!await text.modify(mark.id,{x:mark.after[0]*mm,y:-mark.after[1]*mm})) throw Error('move input mark');
    await guard(board.pcb.uuid);
    for (const [net,layer,x,y,u,v,w] of add)
        if (!await line.create(net,layer,x*mm,-y*mm,u*mm,-v*mm,w*mm,false)) throw Error('route V12');
    await guard(board.pcb.uuid);
    const zones = await eda.pcb_PrimitivePour.getAll();
    if (zones.length!==2 || zones.some(z=>z.getState_Net()!=='GND')) throw Error('unexpected pours');
    for (const z of zones) if (!await z.rebuildCopperRegion()) throw Error('repour GND');
    await guard(board.pcb.uuid);
    if (!await eda.pcb_Document.save()) throw Error('save J1');
    return {all:await pcbs(),errors:await eda.pcb_Drc.check(true,false,true)};
}
if (phase === 'copper') {
    await open(board.pcb.uuid);
    if ((await eda.pcb_PrimitivePour.getAll()).length || (await eda.pcb_PrimitiveVia.getAll()).length ||
        (await eda.pcb_PrimitiveLine.getAll()).length) throw Error('existing copper');
    for (const [net,layer,x,y,u,v,w] of input.lines)
        if (!await eda.pcb_PrimitiveLine.create(net,layer,x*mm,-y*mm,u*mm,-v*mm,w*mm,false)) throw Error('line '+net);
    await guard(board.pcb.uuid);
    for (const [net,x,y] of input.vias)
        if (!await eda.pcb_PrimitiveVia.create(net,x*mm,-y*mm,input.drill*mm,input.via*mm)) throw Error('via');
    await guard(board.pcb.uuid);
    for (const layer of [1,2]) {
        const z = await eda.pcb_PrimitivePour.create(input.ground,layer,rect(input.pour),'solid',false,
            input.ground+'_'+layer,1,8,false);
        if (!z || !await z.rebuildCopperRegion()) throw Error('pour');
    }
    await guard(board.pcb.uuid);
    if (!await eda.pcb_Document.save()) throw Error('save copper');
    return {errors:await eda.pcb_Drc.check(true,false,true)};
}
if (phase === 'resume') {
    await open(board.pcb.uuid);
    const old = input.originalLine;
    if (old) {
        const api = eda.pcb_PrimitiveLine;
        const line = await api.get(old.id);
        const matches = (x,y,point) => Math.hypot(x/mm-point[0],-y/mm-point[1]) < .00001;
        if (!line || line.getState_PrimitiveId() !== old.id || line.getState_PrimitiveLock() !== false ||
            line.getState_Net() !== old.net || line.getState_Layer() !== old.layer ||
            !(Math.abs(line.getState_LineWidth()/mm-old.widthMm) < .00001) ||
            !matches(line.getState_StartX(),line.getState_StartY(),old.start) ||
            !matches(line.getState_EndX(),line.getState_EndY(),old.end))
            throw Error('resume track identity changed');
        await guard(board.pcb.uuid);
        if (!await api.delete([old.id])) throw Error('resume replace line');
    }
    await guard(board.pcb.uuid);
    for (const [net,layer,x,y,u,v,w] of (input.lines||[]))
        if (!await eda.pcb_PrimitiveLine.create(net,layer,x*mm,-y*mm,u*mm,-v*mm,w*mm,false)) throw Error('resume line '+net);
    await guard(board.pcb.uuid);
    for (const [net,x,y] of (input.vias||[]))
        if (!await eda.pcb_PrimitiveVia.create(net,x*mm,-y*mm,input.drill*mm,input.via*mm)) throw Error('resume via '+net);
    await guard(board.pcb.uuid);
    for (const z of await eda.pcb_PrimitivePour.getAll())
        if (!await z.rebuildCopperRegion()) throw Error('resume pour');
    await guard(board.pcb.uuid);
    if (!await eda.pcb_Document.save()) throw Error('save resume');
    return {errors:await eda.pcb_Drc.check(true,false,true)};
}
if (phase === 'verify' || phase === 'reopen') {
    await open(page.uuid);
    if (!(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000})).ok) throw Error('sync');
    const s = eda.sch_ManufactureData, m = eda.pcb_ManufactureData;
    const erc = await eda.sch_Drc.check(true,false,true);
    const files = {'sch.json':await file(await s.getNetlistFile('Board','JLCEDA')),
        'BOM.csv':await file(await s.getBomFile('Board','csv'))};
    if (phase === 'verify') files['sheet.png'] = await file(await s.getPngFile('Board',{width:4800}));
    await open(board.pcb.uuid);
    const errors = await eda.pcb_Drc.check(true,false,true);
    const detailed = await eda.pcb_Drc.checkDetailed({includeGroups:true});
    const fills = [];
    for (const z of await eda.pcb_PrimitivePour.getAll())
        fills.push([z.getState_Net(),z.getState_Layer(),(await z.getCopperRegion())?.getState_PourFills().length]);
    files['pcb.json'] = await file(await m.getNetlistFile('Board','JLCEDA'));
    files['Gerber.zip'] = await file(await m.getGerberFile('Board'));
    if (phase === 'verify' && input.models)
        files['assembly.obj.zip'] = await file(await m.get3DFile('Board','obj',['Component Model'],'Parts',false));
    await guard(board.pcb.uuid);
    if (phase === 'verify' && input.saveAfterChecks && !await eda.pcb_Document.save())
        throw Error('save before independent reopen');
    return {erc,errors,detailed,fills,all:await pcbs(),files};
}
throw Error('unsupported stage');
