// Offline integration with an installed DSH tool registry. No model or running host needed.
import { strict as assert } from 'node:assert'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const [runtime, patch, project] = process.argv.slice(2)
if (!runtime || !patch) throw new Error('Usage: node check_bridge.mjs <DSH package directory> <test patch> [project]')
const req = createRequire(join(resolve(runtime), 'package.json'))
const load = (name) => import(pathToFileURL(req.resolve('@deepseek-ai/' + name)).href)
const { loadOverlayPatches, composeEntries } = await load('dsh-app-boot')
const { Context } = await load('cordis')
const { default: SystemPrompt } = await load('dsh-system-prompt')
const { default: ToolRuntime } = await load('dsh-tools')
const client = await load('dsh-mcp-client')
const rows = loadOverlayPatches('dsh', resolve(patch))
const [row] = composeEntries([rows.filter(p => p.insert?.some(item => item.id === 'mcp-banyu-m7'))])
assert.equal(row.name, '@deepseek-ai/dsh-mcp-client')
assert.equal(row.config.serverName, 'banyu')
const ctx = new Context()
const prefix = 'mcp__banyu__banyu_'
let serial = 0
async function call(name, args = {}) {
  const response = await ctx.tools.execute({ signal: AbortSignal.timeout(30000),
    callId: 'banyu-' + ++serial, name: prefix + name, arguments: args })
  assert.equal(response.isError, false, 'DSH failed: ' + name)
  const result = JSON.parse(response.content[0].text)
  return result
}

try {
  await ctx.plugin(SystemPrompt)
  await ctx.plugin(ToolRuntime)
  await client.apply(ctx, { ...client.Config(row.config), failOnStartupError: true })
  const names = ctx.tools.schemas().map(s => s.name).filter(n => n.startsWith(prefix))
  assert.equal(names.length, 18)
  for (const tool of ['preview_project_change', 'apply_project_change']) assert(names.includes(prefix + tool))
  const info = await call('list_projects')
  assert(Number.isInteger(info.count))
  console.log(JSON.stringify({ tools: names.length, count: info.count, state: info.workspaceState }))
  if (project) {
    const opened = await call('open_project', { project })
    assert.equal(opened.status, 'bound')
    const overview = await call('project_overview')
    assert.equal(overview.pcbSha256, opened.pcbSha256)
    assert.equal(overview.components, opened.parts)
    const status = await call('project_status')
    assert.equal(status.status, 'available')
    console.log(JSON.stringify({ parts: opened.parts, pads: overview.pads,
      status: status.status, bounds: opened.boardBoundsMm }))
  }
} finally {
  await ctx.fiber.dispose()
}
