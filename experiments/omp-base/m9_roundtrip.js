// Only run from check_m9_roundtrip.py on a fresh copy of the public 555 fixture.
const { repair } = __CLI__.args
const p = await eda.dmt_Project.getCurrentProjectInfo()
if (!p || !await eda.dmt_Project.waitForReady(p.uuid, 30000)) throw Error('Project not ready')
const boards = await eda.dmt_Board.getAllBoardsInfo()
const [b] = boards
if (boards.length !== 1 || b.pcb.uuid !== '52caa9452ee66dee' || b.schematic.page.length !== 1)
  throw Error('Unexpected fixture')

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
const id = o => o.getState_PrimitiveId()
const byId = (a, b) => a.id.localeCompare(b.id)
const line = l => ({ id: id(l), net: l.getState_Net(), layer: l.getState_Layer(),
  start: [l.getState_StartX(), l.getState_StartY()], end: [l.getState_EndX(), l.getState_EndY()],
  width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock() })
const identity = { project: p.uuid, board: b.pcb.uuid, page: b.schematic.page[0].uuid }
if (repair) {
  await open(identity.board)
  const lines = (await eda.pcb_PrimitiveLine.getAll()).map(line).sort(byId)
  const { net, layer, start, end, width } = repair.line
  if (JSON.stringify(lines) !== JSON.stringify(repair.expectedLines) ||
      p.uuid !== repair.project ||
      net !== 'VLED' || layer !== 1 || Math.abs(width * 0.0254 - 0.27) > 1e-6 ||
      (await eda.pcb_PrimitivePour.getAll()).length) throw Error('Repair precondition changed')
  for (const [key, pt] of [['ie281', start], ['ie270', end]]) {
    const l = lines.find(item => item.id === key)
    if (!l || l.net !== net || l.layer !== layer ||
        ![l.start, l.end].some(([x, y]) => Math.hypot(x - pt[0], y - pt[1]) < 1e-6)) throw Error('Endpoint changed')
  }
  await guard(identity.board)
  if (repair.inject) {
    const old = lines.find(l => l.id === 'ie273')
    if (!old || old.locked !== false || JSON.stringify(old) !== JSON.stringify(repair.line))
      throw Error('Unexpected target')
    if (!await eda.pcb_PrimitiveLine.delete([old.id])) throw Error('Fault injection failed')
    await guard(identity.board)
    if (!await eda.pcb_Document.save()) throw Error('Fault save failed')
    return { ...identity, removed: old }
  }
  if (lines.some(l => l.id === 'ie273')) throw Error('Unexpected existing line')
  const added = await eda.pcb_PrimitiveLine.create(net, layer, ...start, ...end, width, false)
  if (!added) throw Error('No line created')
  const actual = line(added)
  for (const key of ['start', 'end', 'net', 'layer', 'width', 'locked'])
    if (JSON.stringify(actual[key]) !== JSON.stringify(repair.line[key])) throw Error('Line readback mismatch')
  await guard(identity.board)
  if (!await eda.pcb_Document.save()) throw Error('Save failed')
  return { ...identity, added: actual }
}

await open(identity.page)
if (!(await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 })).ok) throw Error('Schematic sync')
const erc = await eda.sch_Drc.check(true, false, true)
const sch = await file(await eda.sch_ManufactureData.getNetlistFile(b.name, 'JLCEDA'))
const bom = await file(await eda.sch_ManufactureData.getBomFile(b.name, 'csv'))
await open(identity.board)
const drc = await eda.pcb_Drc.check(true, false, true)
const detailed = await eda.pcb_Drc.checkDetailed({ includeGroups: true })
const pcb = await file(await eda.pcb_ManufactureData.getNetlistFile(b.name, 'JLCEDA'))
const lines = (await eda.pcb_PrimitiveLine.getAll()).map(line).sort(byId)
const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  id: id(v), net: v.getState_Net(), x: v.getState_X(), y: v.getState_Y(),
  diameter: v.getState_Diameter(), holeDiameter: v.getState_HoleDiameter()
}))
await guard(identity.board)
return { ...identity, erc, drc, detailed, sch, pcb, bom, lines, vias }
