// Official CLI only. The demo writer is restricted to new copies of the public Breathe fixture.
// The cross-check never saves and runs on two additional disposable copies.
const { demo, pcbId, otherMin, expected } = __CLI__.args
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
const dr = eda.pcb_Drc
const cfg = async () => (await dr.getCurrentRuleConfiguration()).config
const targets = ['ie273','ie286']
const lines = async () => (await eda.pcb_PrimitiveLine.getAll()).map(l => ({
  id:l.getState_PrimitiveId(), net:l.getState_Net(), layer:l.getState_Layer(),
  width:l.getState_LineWidth(), locked:l.getState_PrimitiveLock(),
  start:[l.getState_StartX(),l.getState_StartY()], end:[l.getState_EndX(),l.getState_EndY()]
}))
async function setMin(min, unused) {
  const c = await cfg()
  const track = c.Physics.Track
  const key = Object.keys(track).find(k => track[k].isSetDefault)
  if (!key || !(min > 0) || !Number.isFinite(min)) throw Error('Unsupported rule')
  const form = track[key].form.data
  if (Object.keys(form).join() !== '1') throw Error('Per-layer override')
  form['1'].minValue = min * .0254
  if (unused) {
    const copy = JSON.parse(JSON.stringify(track[key]))
    copy.editName = 'M10unused'
    copy.isSetDefault = false
    copy.form.data['1'].minValue = .0762
    track.M10unused = copy
  }
  await guard()
  if (!await dr.overwriteCurrentRuleConfiguration(c)) throw Error('Rule change rejected')
  await guard()
  const back = (await cfg()).Physics.Track[key].form.data['1']
  if (Math.abs(back.minValue - min * .0254) > 1e-8) throw Error('Rule readback mismatch')
}
if (demo) {
  const all = await lines()
  if (pcbId !== '52caa9452ee66dee' || all.length !== 134 ||
      (await eda.pcb_PrimitivePour.getAll()).length) throw Error('Wrong example')
  for (const [i,id] of targets.entries()) {
    const l = all.find(o => o.id === id)
    const w = demo.widths[i]
    if (!l || l.net !== 'VLED' || l.layer !== i+1 || l.locked !== false ||
        Math.abs(l.width - expected) > 1e-7 || ![4,8].includes(w)) throw Error('Unexpected demo segment')
    await guard()
    if (w !== expected && !await eda.pcb_PrimitiveLine.modify(id,{lineWidth:w})) throw Error('Line change rejected')
  }
  await setMin(demo.min, demo.unused)
  await guard()
  if (!await eda.pcb_Document.save()) throw Error('Save failed')
  return { saved:true, board:pcbId, lines:await lines(), track:(await cfg()).Physics.Track }
}
async function read() {
  await guard()
  const track = (await cfg()).Physics.Track
  const nets = (await dr.getNetRules()).map(n => [n.type,n.name,n.Track])
  const strict = await dr.check(true,false,true)
  const detail = await dr.checkDetailed({includeGroups:true})
  await guard()
  return { track,nets,strict,detail,lines:await lines() }
}
const own = await read()
await setMin(otherMin, false)
const cross = await read()
return { board:pcbId, own, cross }
