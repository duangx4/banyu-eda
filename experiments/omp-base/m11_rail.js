// Bounded CLI adapter for the pinned, self-authored RailCheck lab only.
const { change } = __CLI__.args
const p = await eda.dmt_Project.getCurrentProjectInfo()
if (!p || !await eda.dmt_Project.waitForReady(p.uuid, 30000)) throw Error('Project not ready')
const boards = await eda.dmt_Board.getAllBoardsInfo()
const [b] = boards
if (boards.length !== 1 || b.pcb.uuid !== '326cb20d9cddbd75' ||
    b.schematic.page.length !== 1 || b.schematic.page[0].uuid !== '35f71994feb3454f') throw Error('Wrong fixture')

async function guard(uuid) {
  const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo()
  if (doc?.uuid !== uuid || doc.parentProjectUuid !== p.uuid) throw Error('Wrong document')
}
async function open(uuid) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid)
  if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) throw Error('Not ready')
  await guard(uuid)
}
async function file(blob) {
  if (!blob?.size) throw Error('Empty export')
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(Error('Export read failed'))
    reader.readAsDataURL(blob)
  })
}
if (b.uuid !== 'c5e78aad96052c57' || b.schematic.uuid !== 'd1454de075364b81') throw Error('Wrong board')
async function parts() {
  const all = {}
  for (const c of await eda.pcb_PrimitiveComponent.getAll()) {
    const id = c.getState_PrimitiveId(), ref = c.getState_Designator()
    if (!ref || all[ref]) throw Error('Ambiguous designator')
    const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)
    all[ref] = {id, x:c.getState_X(), y:c.getState_Y(), a:c.getState_Rotation(),
      code:c.getState_SupplierId(), footprint:c.getState_Footprint()?.name,
      pads:pads.map(t => [t.getState_PadNumber(), t.getState_Net(), t.getState_X(), t.getState_Y()])}
  }
  return all
}
const identity = { project: p.uuid, board: b.pcb.uuid, page: b.schematic.page[0].uuid }
const line = l => ({ id: l.getState_PrimitiveId(), net: l.getState_Net(), layer: l.getState_Layer(),
  start: [l.getState_StartX(), l.getState_StartY()], end: [l.getState_EndX(), l.getState_EndY()],
  width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock() })
async function lines() {
  return (await eda.pcb_PrimitiveLine.getAll()).map(line).sort((a,b) => a.id.localeCompare(b.id))
}
async function zones() {
  const list = (await eda.pcb_PrimitivePour.getAll()).sort((a,b) => a.getState_Layer()-b.getState_Layer())
  if (list.length !== 2 || list.some((z,i) => z.getState_Net() !== 'RETURN' || z.getState_Layer() !== i+1))
    throw Error('Unexpected copper zones')
  return list
}
async function fills() {
  const result = []
  for (const z of await zones()) result.push((await z.getCopperRegion()).getState_PourFills())
  return result
}
if (change) {
  await open(identity.board)
  const before = await lines()
  const { ids, width } = change
  if (change.project !== p.uuid || JSON.stringify(before) !== JSON.stringify(change.before) ||
      !Number.isFinite(width) || width < 5 || width > 24 ||
      new Set(ids).size !== ids.length || !ids.length || ids.length > 8) throw Error('Checkpoint mismatch')
  if (JSON.stringify(await parts()) !== JSON.stringify(change.parts) ||
      ids.length !== 1 || ids[0] !== 'ab0d2e33aa677649' || width !== 10) throw Error('Wrong target')
  const copper = await zones()
  for (const id of ids) {
    const old = before.find(o => o.id === id)
    if (!old || old.locked !== false || old.layer !== 1 || old.net === 'RETURN') throw Error('Protected line')
    await guard(identity.board)
    if (!await eda.pcb_PrimitiveLine.modify(id, { lineWidth: width })) throw Error('Modify failed')
  }
  const after = await lines()
  const expected = before.map(o => ids.includes(o.id) ? { ...o, width } : o)
  if (after.length !== expected.length || after.some((o,i) =>
    !Number.isFinite(o.width) || Math.abs(o.width - expected[i].width) > 1e-8 ||
    JSON.stringify({ ...o, width: expected[i].width }) !== JSON.stringify(expected[i])))
    throw Error('Readback mismatch')
  for (const z of copper) {
    await guard(identity.board)
    if (!await z.rebuildCopperRegion()) throw Error('Rebuild failed')
  }
  const rebuilt = await fills()
  await guard(identity.board)
  if (!await eda.pcb_Document.save()) throw Error('Save failed')
  await guard(identity.board)
}
await open(identity.page)
if (!(await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:40000})).ok) throw Error('Sync failed')
const erc = await eda.sch_Drc.check(true,false,true)
const sch = await file(await eda.sch_ManufactureData.getNetlistFile('Board','JLCEDA'))
const bom = await file(await eda.sch_ManufactureData.getBomFile('Board','csv'))
await open(identity.board)
const drc = await eda.pcb_Drc.check(true,false,true)
const detailed = await eda.pcb_Drc.checkDetailed({includeGroups:true})
const pcb = await file(await eda.pcb_ManufactureData.getNetlistFile('Board','JLCEDA'))
await guard(identity.board)
return { ...identity, all: await parts(), erc, errors:drc, detailed, sch, pcb, bom, lines: await lines(), fills: await fills() }
