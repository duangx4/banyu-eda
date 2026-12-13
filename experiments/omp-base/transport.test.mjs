import assert from "node:assert/strict";
import { test } from "bun:test";
import { runCase } from "./live.mjs";

const id = "gpt-6.2-astra";
const key = "offline-fixture";
const tool = { id: "fc_1", call_id: "call_1", type: "function_call", name: "banyu_preview_555",
  arguments: JSON.stringify({ targetPeriodSeconds: 4, preserveRouting: true }), status: "completed" };

function stream(output, model = id) {
  const item = typeof output === "string" ? { id: "msg_1", type: "message", role: "assistant",
    content: [{ type: "output_text", text: output, annotations: [] }], status: "completed" } : output;
  const response = { id: "resp_1", model, status: "completed", output: [item],
    usage: { input_tokens: 30, output_tokens: 12, total_tokens: 42 } };
  const events = [
    { type: "response.created", response: { id: response.id, model, status: "in_progress", output: [] } },
    { type: "response.output_item.added", output_index: 0, item: { ...item, status: "in_progress" } },
    { type: "response.output_item.done", output_index: 0, item },
    { type: "response.completed", response },
  ];
  return new Response(events.map(e => `event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join(""),
    { headers: { "Content-Type": "text/event-stream" } });
}

test("OMP sends one restricted tool and returns matching output in round two", async () => {
  const wire = [];
  const trace = await runCase("ready", id, key, async (url, init) => {
    assert.equal(url, "https://platform.lantian.pro/v1/responses");
    assert.equal(init.redirect, "error");
    assert.equal(init.headers.Authorization, `Bearer ${key}`);
    wire.push(JSON.parse(init.body));
    return stream(wire.length === 1 ? tool : "候选 R4 为 3 MΩ，预测 4.16 秒，请确认。");
  });
  assert.equal(trace.passed, true, JSON.stringify(trace));
  assert.equal(wire.length, 2);
  assert.deepEqual(wire[0].input, [{ role: "user", content: [{ type: "input_text", text: trace.request }] }]);
  assert.ok(!JSON.stringify(wire[0]).includes("RC0603FR-073ML"));
  assert.ok(!JSON.stringify(wire).includes(key));
  const result = wire[1].input.find(i => i.type === "function_call_output");
  assert.deepEqual(JSON.parse(result.output), trace.calls[0].result);
});

test("direct clarification needs no tool or second round", async () => {
  const trace = await runCase("clarify", id, key, () => stream("一个完整周期希望是多少秒？"));
  assert.equal(trace.passed, true, JSON.stringify(trace));
  assert.equal(trace.calls.length, 0);
});

test("the GPT profile's Astra id survives the request and returned model check", async () => {
  const model = "gpt-6.3-astra";
  let sent;
  const trace = await runCase("clarify", model, key, (_url, init) => {
    sent = JSON.parse(init.body).model;
    return stream("一个完整周期希望是多少秒？", model);
  });
  assert.equal(sent, model);
  assert.equal(trace.passed, true);
  assert.equal(trace.rounds[0].modelReturned, model);
});

test("discard successful responses that reflect the credential", async () => {
  const trace = await runCase("clarify", id, key, () => stream(`多少秒？ ${key}`));
  assert.equal(trace.passed, false);
  assert.ok(!JSON.stringify(trace).includes(key));
  assert.equal(trace.answer, undefined);
});

test("custom Chinese requests reach the gateway without a fixed case or predicted answer", async () => {
  const request = "走线不要动，把呼吸周期延长到 4.2 秒。";
  const wire = [];
  const trace = await runCase("custom", id, key, (_url, init) => {
    wire.push(JSON.parse(init.body));
    return stream(wire.length === 1 ? { ...tool,
      arguments: JSON.stringify({ targetPeriodSeconds: 4.2, preserveRouting: true }),
    } : "请确认 R4 的候选阻值。");
  }, false, request);
  assert.equal(wire[0].input[0].content[0].text, request);
  assert.equal(trace.status, "awaiting_confirmation");
  assert.equal(trace.calls[0].args.targetPeriodSeconds, 4.2);
  assert.equal(trace.passed, true);
});

test("an unsupported period returns no proposal", async () => {
  let requests = 0;
  const trace = await runCase("outside", id, key, () => stream(++requests === 1 ? { ...tool,
    arguments: JSON.stringify({ targetPeriodSeconds: 10, preserveRouting: true }),
  } : "已有候选无法满足目标。"));
  assert.equal(trace.passed, true, JSON.stringify(trace));
  assert.equal(trace.status, "blocked");
  assert.equal(trace.calls[0].result.preview, undefined);
});

test("no proposal can be inferred from a text-only claim", async () => {
  const trace = await runCase("ready", id, key, () => stream("已改好 R4，请确认。"));
  assert.equal(trace.passed, false);
  assert.equal(trace.calls.length, 0);
});

test("a substituted model in the final response invalidates the run", async () => {
  let requests = 0;
  const trace = await runCase("ready", id, key, () => ++requests === 1 ? stream(tool)
    : stream("R4 为 3 MΩ，请确认。", "other-model"));
  assert.equal(trace.passed, false);
  assert.equal(trace.rounds[1].modelReturned, "other-model");
  assert.equal(trace.calls.length, 1);
});

test("reject a substituted model before invoking Python", async () => {
  const trace = await runCase("ready", id, key, () => stream(tool, "other-model"));
  assert.equal(trace.passed, false);
  assert.equal(trace.rounds[0].modelReturned, "other-model");
  assert.equal(trace.calls.length, 0);
});

test("an HTTP error cannot retry or echo provider error data", async () => {
  let requests = 0;
  const trace = await runCase("ready", id, key, () => {
    requests++;
    return Response.json({ error: { message: "quota exceeded: provider-private-detail" } }, { status: 403 });
  });
  assert.equal(trace.passed, false);
  assert.equal(requests, 1);
  assert.equal(trace.rounds[0].httpStatus, 403);
  assert.equal(trace.rounds[0].failure, "quota");
  assert.ok(!JSON.stringify(trace).includes("provider-private-detail"));
});

test("a second tool call cannot repeat the preview or start a third request", async () => {
  let requests = 0;
  const trace = await runCase("ready", id, key, () => stream({ ...tool, call_id: `call_${++requests}` }));
  assert.equal(trace.passed, false);
  assert.equal(requests, 2);
  assert.equal(trace.calls.length, 1);
});
