import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { test } from "bun:test";
import { runCase } from "./live.mjs";
import { root } from "./session.mjs";
import { requestedRevision, reviewArguments } from "./x1.mjs";
import { requestedOperation, pcbArguments } from "./pcb.mjs";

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

function reviewCall(revision, extra = {}) {
  return { ...tool, name: "banyu_review_x1", arguments: JSON.stringify({ revision, ...extra }) };
}

test("X1 binds explicit version names without matching revision prefixes", () => {
  for (const [request, expected] of [["看一下 X1-B", "B"], ["有两版，只复核Ｃ．２", "C.2"],
    ["对照两版", "compare"], ["对比 B 和 C.2", "compare"], ["看 C.2.1", null], ["核对 B 版的 C15", "B"],
    ["看 B.1", null], ["比较 B 和 C.3 两版", null], ["X1 的 PCB", null]]) {
    assert.equal(requestedRevision(request), expected, request);
  }
});

test("X1 accepts only one well-formed raw tool call", () => {
  const call = reviewCall("B");
  assert.deepEqual(reviewArguments([call]), { revision: "B" });
  for (const calls of [[call, call], [], [{ ...call, arguments: "{" }], [{ ...call, arguments: "{}" }],
    [reviewCall(null, { path: "other" })]]) assert.equal(reviewArguments(calls), undefined);
});

test("X1 clarification exposes only the review tool and needs no archive", async () => {
  let wire;
  const trace = await runCase("clarify", id, key, (_url, init) => {
    wire = JSON.parse(init.body);
    return stream("你要看哪个版本，B、C.2 还是两版对比？");
  }, false, undefined, "x1");
  assert.equal(trace.passed, true, JSON.stringify(trace));
  assert.deepEqual(wire.tools.map(t => t.name), ["banyu_review_x1"]);
  assert.deepEqual(Object.keys(wire.tools[0].parameters.properties), ["revision"]);
  assert.ok(!JSON.stringify(wire).includes("banyu_preview_555"));
  assert.equal(trace.localEvidence, undefined);
  assert.equal(trace.calls.length, 0);
});

test("X1 rejects unknown revisions, mismatched targets and write attempts before Python", async () => {
  for (const call of [tool, reviewCall("next"), reviewCall("C.2"), reviewCall("B", { path: "other" }),
    reviewCall("B", { confirm: true }), { ...tool, name: "banyu_apply_x1" }]) {
    let requests = 0;
    const trace = await runCase("b", id, key, () => {
      requests++;
      return stream(call);
    }, false, undefined, "x1");
    assert.equal(trace.passed, false, JSON.stringify(trace));
    assert.equal(trace.calls.length, 0, JSON.stringify(call));
    assert.equal(trace.localEvidence, undefined);
    assert.equal(requests, 1);
  }
});

test("a text-only review cannot satisfy a requested X1 comparison", async () => {
  const trace = await runCase("compare", id, key, () => stream("C.2 数据线改善，D0 D2 仍有偏差。"), false, undefined, "x1");
  assert.equal(trace.passed, false);
  assert.equal(trace.localEvidence, undefined);
});

test("X1 custom requests must bind the named board before review", async () => {
  for (const [request, reply] of [["检查 X1-B 的 CAN", reviewCall("C.2")],
    ["检查 X1", reviewCall("B")], ["对照两版的电源", reviewCall("B")],
    ["复核 C.2 版", "已完成检查。"], ["复核 C.2 版", reviewCall("C.2", { approve: true })]]) {
    const trace = await runCase("custom", id, key, () => stream(reply), false, request, "x1");
    assert.equal(trace.passed, false);
    assert.equal(trace.calls.length, 0);
    assert.equal(trace.localEvidence, undefined);
  }
});

test("a null revision returns only a clarification", async () => {
  let requests = 0;
  const trace = await runCase("custom", id, key, () => {
    requests++;
    return stream(reviewCall(null));
  }, false, "看一下 X1 的电源。", "x1");
  assert.equal(trace.passed, true, trace.error);
  assert.equal(trace.status, "clarify");
  assert.equal(trace.localEvidence, undefined);
  assert.equal(requests, 1);
});

const archives = ["X1-B", "X1-C-2-power-20261213-095239-924276"];

function pcbCall(operation, extra = {}) {
  return { ...tool, name: "banyu_preview_pcb", arguments: JSON.stringify({ operation, ...extra }) };
}

test("PCB selection binds one supported change to its baseline", () => {
  for (const [request, expected] of [["C 版的 C22 过孔", "c22"], ["C.1 版输入旁路", "bypass"],
    ["C.2 的 SD 卡优化", "sdio"], ["ＳＤＩＯ 布线", "sdio"], ["改 C220", null], ["X1-B 的 SDIO", null],
    ["只读检查 SDIO", null], ["C.2.1 的 SDIO", null], ["改 C22 和旁路", null], ["处理电源", null],
    ["直接写入 SDIO", null], ["改 CAN 和 SDIO", null], ["C.1 的 C22", null]]) {
    assert.equal(requestedOperation(request), expected, request);
  }
  const call = pcbCall("sdio");
  assert.deepEqual(pcbArguments([call]), { operation: "sdio" });
  for (const calls of [[call, call], [tool], [pcbCall("bypass", { approve: true })], [pcbCall("unknown")],
    [pcbCall(null, { path: "other" })], [{ ...call, arguments: "{" }]]) assert.equal(pcbArguments(calls), undefined);
});

test("PCB rejects extra fields, wrong task, wrong operation and text-only success", async () => {
  for (const reply of [pcbCall("sdio", { confirm: true }), pcbCall("sdio", { path: "other" }),
    pcbCall("sdio", { x: 0 }), pcbCall("c22"), reviewCall("B"), "已改好，请确认。"]) {
    const trace = await runCase("sdio", id, key, () => stream(reply), false, undefined, "pcb");
    assert.equal(trace.passed, false, JSON.stringify(trace));
    assert.equal(trace.calls.length, 0);
    assert.equal(trace.rounds.length, 1);
    assert.equal(trace.reviewSha256, undefined);
  }
});

test("PCB clarification reads no baseline and has no confirmation", async () => {
  for (const reply of [pcbCall(null), "要预览哪个改版？"]) {
    const trace = await runCase("clarify", id, key, () => stream(reply), false, undefined, "pcb");
    assert.equal(trace.passed, true, trace.error);
    assert.equal(trace.status, "clarify");
    assert.equal(trace.localEvidence, undefined);
    assert.equal(trace.directory, undefined);
  }
});

test.skipIf(!["X1-C", "X1-C-c22-20261212-234813", archives[1]].every(run =>
  existsSync(join(root, "native-replay", run, "verification.json"))))(
  "PCB model receives only selection inputs, each local preview stops before a candidate exists", async () => {
    for (const operation of ["c22", "bypass", "sdio"]) {
      const wire = [];
      const trace = await runCase(operation, id, key, (_url, init) => {
        wire.push(JSON.parse(init.body));
        return stream(pcbCall(operation));
      }, false, undefined, "pcb");
      assert.equal(trace.passed, true, trace.error);
      assert.equal(wire.length, 1);
      assert.deepEqual(wire[0].tools.map(t => t.name), ["banyu_preview_pcb"]);
      assert.deepEqual(Object.keys(wire[0].tools[0].parameters.properties), ["operation"]);
      assert.doesNotMatch(JSON.stringify(wire), /function_call_output|native-replay|\.epcb2|37\.95|reviewSha256|[a-f0-9]{64}/);
      assert.equal(trace.localEvidence.operation, operation);
      assert.equal(trace.status, "awaiting_confirmation");
      assert.equal(existsSync(join(trace.directory, "review.json")), true);
      assert.equal(existsSync(join(trace.directory, "decision.json")), false);
      assert.equal(existsSync(join(root, "native-replay", trace.localEvidence.candidate)), false);
    }
  });

test.skipIf(!archives.every(run => existsSync(join(root, "native-replay", run, "verification.json"))))(
  "X1 ends the model session before measuring either board and sends no findings", async () => {
    const wire = [];
    const trace = await runCase("compare", id, key, (_url, init) => {
      wire.push(JSON.parse(init.body));
      return stream(reviewCall("compare"));
    }, false, undefined, "x1");
    assert.equal(trace.passed, true, trace.error);
    assert.equal(trace.localEvidence.B.pins, 356);
    assert.equal(trace.localEvidence["C.2"].sdio.delta_mm.data_range, 6.174);
    assert.equal(trace.editor, undefined);
    assert.equal(wire.length, 1);
    assert.deepEqual(trace.calls[0].result, { status: "queued", revision: "compare" });
    assert.equal(trace.status, "reviewed");
    assert.match(trace.answer, /10\.489.*6\.174/);
    assert.match(trace.answer, /D0.*D2/);
    const out = trace.summary;
    assert.deepEqual(out.boards.B.clockOutliers, ["D0", "D2"]);
    assert.deepEqual(out.boards["C.2"].dataLoops, ["D3"]);
    assert.equal(out.comparison.dataSpreadReduced, true);
    assert.doesNotMatch(JSON.stringify(wire), /function_call_output|clockOutliers|native-replay|main_paths|D0|C15|\.epcb2|6\.174|localEvidence|[a-f0-9]{64}/);
  });
