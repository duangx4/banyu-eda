// Official CLI only. Runs against disposable copies created by check_m10_independent.py.
const { action, pcbId, target, net, width, minMil, expectedWidth } = __CLI__.args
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
async function tracks() { return (await eda.pcb_PrimitiveLine.getAll()).map(line => ({
  id: line.getState_PrimitiveId(), net: line.getState_Net(), layer: line.getState_Layer(),
  width: line.getState_LineWidth(), locked: line.getState_PrimitiveLock(),
  start: [line.getState_StartX(), line.getState_StartY()], end: [line.getState_EndX(), line.getState_EndY()]
})) }
async function config() { return (await eda.pcb_Drc.getCurrentRuleConfiguration()).config }
const current = await tracks()
const item = current.find(line => line.id === target)
if (!item || item.net !== net || item.layer !== 1 || item.locked) throw Error('Held-out object mismatch')

if (action === 'fault') {
  if (Math.abs(item.width - expectedWidth) > 1e-7) throw Error('Unexpected baseline width')
  await guard()
  if (!await eda.pcb_PrimitiveLine.modify(target, { lineWidth: width })) throw Error('Width edit failed')
  if (!await eda.pcb_Document.save()) throw Error('Fault freeze failed')
  const saved = (await tracks()).find(line => line.id === target)
  return { saved: true, width: saved.width }
}

if (action === 'relax') {
  const cfg = await config()
  const rules = cfg.Physics.Track
  const name = Object.keys(rules).find(key => rules[key].isSetDefault)
  if (!name || Object.keys(rules[name].form.data).join() !== '1') throw Error('Unsupported default rule')
  rules[name].form.data['1'].minValue = minMil * .0254
  await guard()
  if (!await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg)) throw Error('Rule change failed')
  if (!await eda.pcb_Document.save()) throw Error('Rule save failed')
  return { saved: true, minMil: rules[name].form.data['1'].minValue / .0254 }
}

if (action !== 'read') throw Error('Unsupported action')
const cfg = await config()
const rules = cfg.Physics.Track
const name = Object.keys(rules).find(key => rules[key].isSetDefault)
if (!name || Object.keys(rules[name].form.data).join() !== '1') throw Error('Unsupported default rule')
rules[name].form.data['1'].minValue = minMil * .0254
await guard()
if (!await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg)) throw Error('Rule check setup failed')
const currentRule = (await config()).Physics.Track[name]
if (Math.abs(currentRule.form.data['1'].minValue - minMil * .0254) > 1e-8) throw Error('Rule readback mismatch')
const strict = await eda.pcb_Drc.check(true, false, true)
const detail = await eda.pcb_Drc.checkDetailed({ includeGroups: true })
await guard()
return { board: pcbId, track: (await config()).Physics.Track,
  nets: (await eda.pcb_Drc.getNetRules()).map(rule => [rule.type, rule.name, rule.Track]),
  strict, detail, lines: await tracks() }
