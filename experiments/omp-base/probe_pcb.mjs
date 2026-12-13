import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { TERMINAL_TOOL_RESULT_ABORT_REASON } from "@oh-my-pi/pi-agent-core";
import { cwd, version, withPreviewSession } from "./session.mjs";
import { finishPCB, pcbPreview, requestedOperation } from "./pcb.mjs";
import cases from "./pcb_cases.json" with { type: "json" };

const { createMockModel, registerMockApi } = await import("@oh-my-pi/pi-ai/providers/mock");
registerMockApi();
const which = Bun.argv[2];
assert.ok(["c22", "bypass", "sdio"].includes(which));
const [request, operation] = cases[which];
assert.equal(requestedOperation(request), operation);
const tool = pcbPreview();
const args = { operation };
const model = createMockModel({ responses: [{ content: [{ type: "toolCall", name: tool.name, arguments: args }] }] });
const trace = { which, request, calls: [] };
await withPreviewSession(model, tool, async session => {
  session.subscribe(event => {
    if (event.type === "tool_execution_end") session.agent.abort(TERMINAL_TOOL_RESULT_ABORT_REASON);
  });
  await session.prompt(request);
  assert.equal(model.calls.length, 1);
  assert.deepEqual(model.calls[0].context.tools.map(t => t.name), [tool.name]);
  const last = session.state.messages.at(-1);
  assert.equal(last.role, "toolResult");
  assert.ok(!last.isError && last.toolName === tool.name);
  trace.calls.push({ args, result: JSON.parse(last.content[0].text) });
});
finishPCB(trace, operation, join(cwd, which));
const result = JSON.stringify({ provider: "mock", omp: version, bun: Bun.version, run: cwd, trace });
writeFileSync(join(cwd, "result.json"), result + "\n", { flag: "wx" });
console.log(result);
