// Offline integration with an installed DSH tool registry. No model or running host needed.
import { strict as assert } from 'node:assert'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const [runtime, patch, project, mode] = process.argv.slice(2)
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
  assert.equal(response.isError, false, 'DSH failed: ' + name + ' ' + (response.content[0]?.text || '').slice(0,500))
  const result = JSON.parse(response.content[0].text)
  return result
}

try {
  await ctx.plugin(SystemPrompt)
  await ctx.plugin(ToolRuntime)
  await client.apply(ctx, { ...client.Config(row.config), failOnStartupError: true })
  const names = ctx.tools.schemas().map(s => s.name).filter(n => n.startsWith(prefix))
  assert.equal(names.length, 12)
  for (const tool of ['pcb_context', 'list_projects', 'open_project']) assert(names.includes(prefix + tool))
  for (const tool of ['create_board', 'verify_board', 'apply_project_change', 'preview_pcb_plan']) assert(!names.includes(prefix + tool))
  const info = await call('list_projects')
  assert(Number.isInteger(info.count))
  console.log(JSON.stringify({ tools: names.length, count: info.count, state: info.workspaceState }))
  if (project) {
    const opened = await call('open_project', { project })
    assert.equal(opened.status, 'bound')
    const overview = await call('project_overview')
    assert.equal(overview.pcbSha256, opened.pcbSha256)
    assert.equal(overview.components, opened.parts)
    const ctx = await call('pcb_context', { include_review: true, limit: 1 })
    assert.equal(ctx.savedEvidence.freshness, 'unknown')
    assert.equal(ctx.reviewFacts.scope, 'whole_board')
    assert.equal(ctx.pcbSha256, opened.pcbSha256)
    if (mode) {
      const expected = { '--paths-555': 'saved_centerlines', '--fault-555': 'no_supported_chain',
        '--repair-555': 'rounded_line_candidate' }[mode]
      assert(expected, 'Unknown 555 test mode')
      // Public practice board only. Use the installed client's actual JSON path.
      const missing = await call('pcb_context', { paths_only: true })
      assert.equal(missing.status, 'unavailable')
      assert.equal(missing.applied, false)
      assert.match(missing.message, /paths_only 需要 path_pairs/)
      const path_pairs = ['C5.1', 'C7.1'].map(end => ({ start: 'U2.8', end }))
      const brief = await call('pcb_context', { path_pairs, paths_only: true })
      const full = await call('pcb_context', { path_pairs, limit: 1 })
      for (const result of [brief, full]) {
        assert.equal(result.pcbSha256, opened.pcbSha256)
        assert.equal(result.applied, false)
        assert.equal(result.savedEvidence.freshness, 'unknown')
      }
      assert.equal(brief.pathSummary.electricalConnectivityVerified, false)
      const paths = brief.pathSummary.paths
      assert.deepEqual(paths.map(p => [p.start, p.end]), [['U2.8', 'C5.1'], ['U2.8', 'C7.1']])
      assert.deepEqual(paths.map(p => p.reason), [expected, 'saved_centerlines'])
      assert.equal(full.pathEvidence.length, paths.length)
      paths.forEach((p, i) => {
        assert.equal(p.reason, full.pathEvidence[i].reason)
        assert.equal(full.pathEvidence[i].electricalConnectivityVerified, false)
        assert.deepEqual(p.orderedIds, full.pathEvidence[i].steps.map(s => s.id))
        assert.equal(p.planarLengthMil, full.pathEvidence[i].planarLengthMil)
        assert(!('endpointComparison' in p))
        const comparison = full.pathEvidence[i].endpointComparison
        if (p.reason === 'no_supported_chain') {
          assert.equal(p.status, 'unknown')
          assert.equal(p.orderedIds.length, 0)
          assert(p.planarLengthMil == null)
          assert.equal(comparison.status, 'unique')
          assert.deepEqual(comparison.startSide.traceIds, ['ie274', 'ie281'])
          assert.deepEqual(comparison.endSide.traceIds, ['ie270'])
          assert(Math.abs(comparison.separationMil - 47.32604441) < 1e-6)
          return
        }
        assert(comparison == null)
        assert.equal(p.status, 'chain_found')
        assert.equal(p.layerChanges, i * 2)
        const tolerance = p.reason === 'rounded_line_candidate' ? .00015 : 1e-5
        assert(Math.abs(p.planarLengthMil - [108.152816, 736.944044][i]) < tolerance)
      })
      console.log(JSON.stringify({ missingPairHint: true, expected, pcb: opened.pcbSha256,
        endpointComparison: full.pathEvidence[0].endpointComparison ?? null,
        lengthsMil: paths.map(p => p.planarLengthMil) }))
    }
    const status = await call('project_status')
    assert.equal(status.status, 'available')
    console.log(JSON.stringify({ parts: opened.parts, pads: overview.pads,
      status: status.status, bounds: opened.boardBoundsMm }))
  }
} finally {
  await ctx.fiber.dispose()
}
