// Official CLI only. Runs against disposable copies created by check_m10_independent.py.
const { action, pcbId, target, net, width, newMin, oldMin, expectedWidth } = __CLI__.args
const project = await eda.dmt_Project.getCurrentProjectInfo()
if (!project || !await eda.dmt_Project.waitForReady(project.uuid, 30000)) throw Error('Project not ready')
const boards = await eda.dmt_Board.getAllBoardsInfo()
if (boards.length !== 1 || boards[0].pcb.uuid !== pcbId) throw Error('Wrong board')
const tab = await eda.dmt_EditorControl.openDocument(pcbId)
if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) throw Error('Not ready')
async function guard() {
  const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo()
  if (doc?.uuid !== pcbId || doc.parentProjectUuid !== project.uuid) throw Error('Wrong document')
}
await guard()
const all = await eda.pcb_PrimitiveLine.getAll()
const item = all.find(line => line.getState_PrimitiveId() === target)
if (!item || item.getState_Net() !== net || item.getState_Layer() !== 1 || item.getState_PrimitiveLock())
  throw Error('Held-out object mismatch')
const currentWidth = item.getState_LineWidth()
if (action === 'write') {
  if (Math.abs(currentWidth - expectedWidth) > 1e-7) throw Error('Unexpected baseline width')
  await guard()
  if (!await eda.pcb_PrimitiveLine.modify(target, { lineWidth: width })) throw Error('Width edit failed')
  const cfg = (await eda.pcb_Drc.getCurrentRuleConfiguration()).config
  const track = cfg.Physics.Track
  const key = Object.keys(track).find(name => track[name].isSetDefault)
  if (!key || Object.keys(track[key].form.data).join() !== '1') throw Error('Unsupported default rule')
  track[key].form.data['1'].minValue = newMin * .0254
  await guard()
  if (!await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg)) throw Error('Rule edit failed')
  if (!await eda.pcb_Document.save()) throw Error('Save failed')
  const savedLine = (await eda.pcb_PrimitiveLine.getAll()).find(line => line.getState_PrimitiveId() === target)
  return { saved: true, target, width: savedLine.getState_LineWidth() }
}
if (action === 'freeze') {
  if (Math.abs(currentWidth - expectedWidth) < 1e-7 && await eda.pcb_Document.save())
    return { saved: true, target, width: currentWidth }
  throw Error('Baseline freeze failed')
}
const cfg = (await eda.pcb_Drc.getCurrentRuleConfiguration()).config
const track = cfg.Physics.Track
const key = Object.keys(track).find(name => track[name].isSetDefault)
if (!key || Object.keys(track[key].form.data).join() !== '1') throw Error('Unsupported default rule')
const min = expectedWidth
track[key].form.data['1'].minValue = min * .0254
await guard()
if (!await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg)) throw Error('Rule check setup failed')
const own = (await eda.pcb_Drc.getCurrentRuleConfiguration()).config.Physics.Track[key].form.data['1']
if (Math.abs(own.minValue - min * .0254) > 1e-8) throw Error('Rule readback mismatch')
const strict = await eda.pcb_Drc.check(true, false, true)
const detail = await eda.pcb_Drc.checkDetailed({ includeGroups: true })
await guard()
return { board: pcbId, track, nets: (await eda.pcb_Drc.getNetRules()).map(n => [n.type,n.name,n.Track]),
  strict, detail,
  lines: (await eda.pcb_PrimitiveLine.getAll()).map(line => ({
    id: line.getState_PrimitiveId(), net: line.getState_Net(), layer: line.getState_Layer(),
    width: line.getState_LineWidth(), locked: line.getState_PrimitiveLock(),
    start: [line.getState_StartX(), line.getState_StartY()], end: [line.getState_EndX(), line.getState_EndY()]
  })) }
