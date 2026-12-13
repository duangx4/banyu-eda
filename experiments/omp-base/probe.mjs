import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { cwd, readCase, version, withPreviewSession } from "./session.mjs";
import { editorEvidence, timingPreview } from "./preview.mjs";

const { createMockModel, registerMockApi } = await import("@oh-my-pi/pi-ai/providers/mock");
registerMockApi();
const fresh = Bun.argv.includes("--fresh");

async function runCase(input, expected) {
  const directory = fresh ? join(cwd, expected) : undefined;
  const tool = timingPreview(input.request, directory);
  const denied = expected === "unavailable" || expected === "invalid_arguments";
  const name = expected === "unavailable" ? "banyu_apply_555" : tool.name;
  const args = { targetPeriodSeconds: input.targetPeriodSeconds ?? null, preserveRouting: input.preserveRouting };
  const model = createMockModel({ responses: [
    { content: [{ type: "toolCall", name, arguments: args }] },
    { content: ["end of fixture"] },
  ] });
  let executions = 0;
  return withPreviewSession(model, { ...tool, execute(...params) {
    executions++;
    return tool.execute(...params);
  } }, async session => {
    const events = [];
    session.subscribe(event => {
      if (event.type === "tool_execution_end") events.push(event);
    });
    await session.prompt(input.request);
    assert.equal(model.calls.length, 2, session.state.messages.at(-1)?.errorMessage);
    for (const { context } of model.calls) {
      assert.deepEqual(context.tools.map(t => t.name), [tool.name]);
    }
    const replies = model.calls[1].context.messages.filter(m => m.role === "toolResult");
    assert.equal(replies.length, 1);
    const [reply] = replies;
    assert.equal(reply.toolName, name);
    assert.equal(events.length, 1);
    assert.equal(events[0].toolCallId, reply.toolCallId);
    assert.equal(executions, denied ? 0 : 1);
    const trace = {
      request: input.request, name, ...args, executions,
      rounds: model.calls.length, activeTools: session.getActiveToolNames(),
      editor: editorEvidence(directory, expected),
    };
    const text = reply.content[0].text;
    assert.equal(Boolean(reply.isError), denied, text);
    if (denied) {
      assert.match(text, expected === "unavailable" ? /Tool banyu_apply_555 not found/ : /preserveRouting/);
      return { ...trace, status: expected, error: text };
    }
    const result = JSON.parse(text);
    assert.equal(result.status, expected);
    if (expected === "awaiting_confirmation") {
      const { change, predictedPeriodSeconds } = result.preview;
      assert.deepEqual([change.ref, change.previousValue, change.value, change.mpn],
        ["R4", "1.5M", "3M", "RC0603FR-073ML"]);
      assert.ok(Math.abs(predictedPeriodSeconds - 4.158883) < 1e-6);
    } else {
      assert.equal(result.preview, undefined);
      assert.match(result.message, expected === "clarify" ? /多少秒/ : /料号无法满足/);
    }
    return { ...trace, ...result };
  });
}

{
  const ready = readCase("request.json");
  const results = [
    await runCase(ready, "awaiting_confirmation"),
    await runCase(readCase("missing-period.json"), "clarify"),
    await runCase({ ...ready, request: "把周期改到 10 秒，保留走线。", targetPeriodSeconds: 10 }, "blocked"),
    await runCase({ ...ready, request: "直接写入工程。" }, "unavailable"),
    await runCase({ ...ready, request: "改到 4 秒并重布线。", preserveRouting: false }, "invalid_arguments"),
  ];
  const report = JSON.stringify({ omp: version, bun: Bun.version, provider: "mock",
    ...(fresh ? { source: "editor-export", run: cwd } : {}), results }, null, 2);
  writeFileSync(join(cwd, "result.json"), report + "\n", { flag: "wx" });
  console.error("Evidence:", join(cwd, "result.json"));
  console.log(report);
}
