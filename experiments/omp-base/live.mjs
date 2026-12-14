import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { cwd, readCase, version, withPreviewSession } from "./session.mjs";
import { gatewayModel } from "./gateway.mjs";
import { editorEvidence, timingPreview } from "./preview.mjs";
import { finishX1, requestedRevision, x1Review } from "./x1.mjs";
import { finishPCB, pcbPreview, requestedOperation } from "./pcb.mjs";
import pcbCases from "./pcb_cases.json" with { type: "json" };
import { finishJ2, j2Preview } from "./j2.mjs";
import j2Cases from "./j2_cases.json" with { type: "json" };
import { TERMINAL_TOOL_RESULT_ABORT_REASON } from "@oh-my-pi/pi-agent-core";
import x1Cases from "./x1_cases.json" with { type: "json" };

const cases = {
  ready: [readCase("request.json").request, 4, "awaiting_confirmation"],
  clarify: [readCase("missing-period.json").request, null, "clarify"],
  outside: ["把周期改到 10 秒，保留走线。", 10, "blocked"],
};

const tasks = { "555": cases, x1: x1Cases, pcb: pcbCases, j2: j2Cases };

function checkTransport(trace, singleRound) {
  assert.equal(trace.rounds.length, singleRound ? 1 : trace.calls.length + 1);
  for (const round of trace.rounds) {
    assert.equal(round.httpStatus, 200);
    assert.equal(round.status, "completed");
    assert.equal(round.modelReturned, trace.modelRequested);
  }
  if (singleRound) return;
  assert.ok(trace.answer?.trim());
  if (trace.calls.length) {
    assert.equal(trace.calls.length, 1);
    assert.equal(trace.rounds[1].resultReturned, true);
    assert.ok(trace.calls[0].result);
  }
}

function validateCase(trace, target, status) {
  if (status === "clarify") assert.match(trace.answer, /秒|多长|多久/);
  if (target === null && !trace.calls.length) return;
  assert.equal(trace.calls.length, 1);
  const [call] = trace.calls;
  assert.deepEqual(call.args, { targetPeriodSeconds: target, preserveRouting: true });
  assert.equal(call.result.status, status);
  if (status === "awaiting_confirmation") {
    assert.match(trace.answer, /R4/i);
    assert.match(trace.answer, /确认|同意|批准/);
    const { change, predictedPeriodSeconds } = call.result.preview;
    assert.deepEqual([change.ref, change.previousValue, change.value, change.mpn],
      ["R4", "1.5M", "3M", "RC0603FR-073ML"]);
    assert.ok(Math.abs(predictedPeriodSeconds - 4.158883) < 1e-6);
  } else {
    assert.equal(call.result.preview, undefined);
    if (status === "blocked") assert.match(trace.answer, /无法|不能|没有|不足|不满足|超出|不支持|未找到/);
  }
}

export async function runCase(which, id, key, send, fresh = false, customRequest, task = "555", fromTask) {
  assert.ok(task === "555" || (["x1", "pcb", "j2"].includes(task) && !fresh));
  const x1 = task === "x1";
  const pcb = task === "pcb";
  const j2 = task === "j2";
  const singleRound = x1 || pcb || j2;
  const [request, target, expected] = which === "custom" ? [customRequest] : tasks[task][which];
  assert.ok(request?.trim());
  assert.ok(!fromTask || ((x1 || pcb) && which === "custom"));
  const selection = x1 ? requestedRevision(request, fromTask) : pcb ? requestedOperation(request, fromTask) : undefined;
  const trace = { which, request, modelRequested: id, rounds: [], calls: [], passed: false };
  const directory = fresh ? join(cwd, which) : undefined;
  const tool = x1 ? x1Review() : pcb ? pcbPreview() : j2 ? j2Preview() : timingPreview(request, directory);
  const model = gatewayModel(id, request, key, trace.rounds, tool.name, send);
  try {
    await withPreviewSession(model, { ...tool, async execute(callId, args, ...rest) {
      assert.equal(trace.calls.length, 0);
      assert.equal(trace.rounds[0].modelReturned, id);
      assert.equal(trace.rounds[0].status, "completed");
      if (singleRound) {
        assert.deepEqual(trace.rounds[0].reviewArgs, args);
        if (j2) {
          if (which !== "custom") assert.deepEqual(args, target);
        } else assert.deepEqual(args, x1 ? { revision: selection } : { operation: selection });
      }
      const call = { args };
      trace.calls.push(call);
      const output = await tool.execute(callId, args, ...rest);
      call.result = output.details;
      return output;
    } }, async session => {
      if (singleRound) session.subscribe(event => {
        if (event.type === "tool_execution_end") session.agent.abort(TERMINAL_TOOL_RESULT_ABORT_REASON);
      });
      await session.prompt(request);
      const last = session.state.messages.at(-1);
      if (singleRound && last?.role === "toolResult") {
        assert.ok(!last.isError && last.toolName === tool.name);
        assert.deepEqual(JSON.parse(last.content[0].text), trace.calls[0].result);
        return;
      }
      assert.equal(last?.role, "assistant");
      if (last.stopReason !== "stop") {
        trace.stopReason = last.stopReason;
        throw new Error(last.errorMessage || "Incomplete model response");
      }
      trace.answer = last.content.filter(item => item.type === "text").map(item => item.text).join("");
    });
    checkTransport(trace, singleRound);
    trace.status = trace.calls[0]?.result.status ?? "reply_only";
    const chosen = which === "custom" ? selection : target;
    if (x1) finishX1(trace, chosen, fromTask);
    if (pcb) finishPCB(trace, chosen, join(cwd, which), fromTask);
    if (j2) {
      finishJ2(trace, join(cwd, which));
      if (which !== "custom") assert.equal(trace.status, expected);
    }
    if (!singleRound && which !== "custom") validateCase(trace, target, expected);
    if (!singleRound) trace.editor = editorEvidence(directory, trace.status);
    trace.passed = true;
  } catch (error) {
    trace.error = String(error.message).replaceAll(key, "[redacted]").slice(0, 300);
  }
  // A gateway can echo its own headers even in a nominally successful SSE response.
  if (JSON.stringify(trace).includes(JSON.stringify(key).slice(1, -1))) {
    return { which, passed: false, error: "Gateway returned credential material; trace discarded" };
  }
  return trace;
}

if (import.meta.main) {
  const [model, which, mode] = Bun.argv.slice(2);
  const { key, request, profile, task = "555", fromTask } = JSON.parse(await Bun.stdin.text());
  const fresh = mode === "fresh";
  const source = task !== "555" ? `${task}-archive` : fresh ? "editor-export" : "archived-bom";
  const report = { omp: version, bun: Bun.version, profile, task, source, results: [] };
  const file = join(cwd, "result.json");
  console.error("Evidence:", file);
  for (const name of which === "all" ? Object.keys(tasks[task]) : [which]) {
    const trace = await runCase(name, model, key, undefined, fresh, request, task, fromTask);
    report.results.push(trace);
    writeFileSync(file, JSON.stringify(report, null, 2) + "\n");
    const { localEvidence, summary, angles, ...display } = trace;
    console.log(JSON.stringify(display));
    if (!trace.passed) {
      process.exitCode = 1;
      break;
    }
  }
}
