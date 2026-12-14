import assert from "node:assert/strict";
import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { TERMINAL_TOOL_RESULT_ABORT_REASON } from "@oh-my-pi/pi-agent-core";
import { cwd, version, withPreviewSession } from "./session.mjs";
import { finishJ2, j2Preview } from "./j2.mjs";
import cases from "./j2_cases.json" with { type: "json" };

const { createMockModel, registerMockApi } = await import("@oh-my-pi/pi-ai/providers/mock");
registerMockApi();
const results = [];
const tool = j2Preview();
for (const [which, [request, args, expected]] of Object.entries(cases)) {
  const content = args ? { type: "toolCall", name: tool.name, arguments: args } : "请提供线序和内壁位置。";
  const model = createMockModel({ responses: [{ content: [content] }] });
  const trace = { which, request, calls: [] };
  await withPreviewSession(model, tool, async session => {
    session.subscribe(event => {
      if (event.type === "tool_execution_end") session.agent.abort(TERMINAL_TOOL_RESULT_ABORT_REASON);
    });
    await session.prompt(request);
    assert.equal(model.calls.length, 1);
    const last = session.state.messages.at(-1);
    if (args) {
      assert.equal(last.role, "toolResult");
      assert.ok(!last.isError && last.toolName === tool.name);
      trace.calls.push({ args, result: JSON.parse(last.content[0].text) });
    } else {
      assert.equal(last.role, "assistant");
      trace.answer = last.content[0].text;
    }
  });
  const directory = join(cwd, which);
  finishJ2(trace, directory);
  assert.equal(trace.status, expected);
  assert.equal(existsSync(directory), which === "ready");
  assert.ok(!existsSync(join(directory, "revision")));
  results.push(trace);
}
const result = JSON.stringify({ provider: "mock", omp: version, bun: Bun.version, run: cwd, results }, null, 2);
writeFileSync(join(cwd, "result.json"), result + "\n", { flag: "wx" });
console.log(result);
