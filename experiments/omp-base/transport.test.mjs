import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { test } from "bun:test";
import { runCase } from "./live.mjs";
import { choose } from './board.mjs';
import { root } from "./session.mjs";
import { requestedRevision, reviewArguments } from "./x1.mjs";
import { requestedOperation, pcbArguments } from "./pcb.mjs";
import j2Cases from "./j2_cases.json" with { type: "json" };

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

const board = { id, key, request: '检查电源线的直角，给我一个改法',
  catalog: { angles: '夹角', reference: '参考铜', mask: '阻焊' } };

test('board session composes checks, returning only counts before each selection', async () => {
  const tools = Object.keys(board.catalog);
  let i = 0;
  const trace = await choose(board, async () => ({ count: 3 }), (_url, init) => {
    const wire = JSON.parse(init.body);
    assert.deepEqual(wire.tools.map(t => t.name).sort(), [...tools].sort());
    assert.equal(wire.input.filter(m => m.type === 'function_call_output').length, i);
    const name = tools[i++];
    return stream(name ? { ...tool, name, id: `fc_${i}`, call_id: `call_${i}`, arguments: '{}' } : '完成');
  });
  assert.deepEqual(trace, { model: id, rounds: 4, tools });
});

test('unknown, repeated or parameterised checks never reach the host twice', async () => {
  for (const [name, args, expected] of [['approve', '{}', 0], ['angles', '{"write":true}', 0], ['mask', '{}', 1]]) {
    let reads = 0;
    await assert.rejects(choose(board, async () => ({ count: ++reads }), () => stream({ ...tool, name, arguments: args })));
    assert.equal(reads, expected);
  }
});

test('layout previews and design reviews compose without exposing host data', async () => {
  for (const [request, names] of [
    ['预览 R4 向右移动 0.1 mm', ['layout','move','impact']],
    ['检查物料和电源', ['bom','power']],
  ]) {
    let i = 0;
    const catalog = Object.fromEntries(names.map(name => [name, name]));
    const trace = await choose({ ...board, request, catalog }, async () => ({ items: 12 }), (_url, init) => {
      const wire = JSON.parse(init.body);
      for (const row of wire.input.filter(m => m.type === 'function_call_output'))
        assert.deepEqual(JSON.parse(row.output), { items: 12 });
      assert.ok(!init.body.includes('native-replay'));
      const name = names[i++];
      return stream(name ? { ...tool, name, id:`fc_${i}`, call_id:`call_${i}`, arguments:'{}' } : '完成');
    });
    assert.deepEqual(trace.tools,names);
  }
});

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

test("C.3 and candidate are distinct, with no fallback from a named candidate", () => {
  assert.equal(requestedRevision("复核 C.3 版"), "C.3");
  assert.equal(requestedRevision("比较 C.3 与 C.2"), "sdio_diff");
  assert.equal(requestedRevision("复核上一步候选"), null);
  assert.equal(requestedRevision("复核上一步候选", "local"), "candidate");
  assert.equal(requestedRevision("复核 C.3", "local"), null);
  assert.equal(requestedRevision("复核 B、C.2、C.3"), null);
  assert.equal(requestedOperation("继续改 CAN"), null);
  assert.equal(requestedOperation("继续改 CAN", "local"), "can");
  assert.equal(requestedOperation("预览 C.2 CAN"), null);
  assert.equal(requestedOperation("预览 C.3 晶振", "local"), null);
  assert.equal(requestedOperation("预览降压回路"), "buck");
  assert.equal(requestedOperation("预览 C.3 的晶振改版"), "crystal");
  assert.equal(requestedOperation("预览 CAN 和晶振"), null);
});

test("local task path is not a model input, and cannot be selected by the model", async () => {
  let wire;
  const trace = await runCase("custom", id, key, (_url, init) => {
    wire = JSON.parse(init.body);
    return stream(reviewCall("candidate", { directory: "wrong" }));
  }, false, "复核上一步候选。", "x1", "native-replay/omp-preview-private/custom");
  assert.equal(trace.passed, false);
  assert.deepEqual(trace.calls, []);
  assert.doesNotMatch(JSON.stringify(wire), /private|native-replay|directory|fromTask/);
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

function j2Call(args) {
  return { ...tool, name: "banyu_preview_j2", arguments: JSON.stringify(args) };
}

test("J2 uses one round, keeps board data local and offers confirmation only for the positive fixture", async () => {
  for (const [name, [request, args, status]] of Object.entries(j2Cases)) {
    const wire = [];
    const t = await runCase(name, id, key, (_url, init) => {
      wire.push(JSON.parse(init.body));
      return stream(args ? j2Call(args) : "请确认针序和外壳内壁位置？");
    }, false, undefined, "j2");
    assert.equal(t.passed, true, t.error);
    assert.equal(t.status, status);
    assert.equal(wire.length, 1);
    assert.deepEqual(wire[0].tools.map(v => v.name), ["banyu_preview_j2"]);
    assert.equal(wire[0].input[0].content[0].text, request);
    assert.doesNotMatch(JSON.stringify(wire), /native-replay|reviewSha256|function_call_output|S2B-PH-K|\.epcb2/);
    assert.equal(t.calls.length, args ? 1 : 0);
    if (name === "ready") {
      assert.match(t.reviewSha256, /^[0-9a-f]{64}$/);
      assert.ok(existsSync(join(t.directory, "review.json")));
      assert.ok(!existsSync(join(t.directory, "decision.json")) && !existsSync(join(t.directory, "revision")));
    } else assert.ok(!t.directory && !t.reviewSha256);
    if (name === "reversed") assert.equal(t.localEvidence.polarityMismatches.length, 2);
    if (name === "interference") assert.equal(t.localEvidence.clearance.intrusionMm, 1);
    if (name === "clarify") assert.match(t.clarification, /针序/);
  }
});

test("J2 drops substituted pins, approval fields, invalid dimensions and false completion", async () => {
  const args = j2Cases.ready[1];
  for (const reply of [j2Call(j2Cases.reversed[1]), j2Call({ ...args, approve: true }),
    j2Call({ ...args, wallYmm: "14.25" }), j2Call({ ...args, wallYmm: -1 }), "已完成线序和外壳核对。", tool]) {
    const t = await runCase("ready", id, key, () => stream(reply), false, undefined, "j2");
    assert.ok(!t.passed && !t.calls.length && !t.reviewSha256, JSON.stringify(t));
  }
});

test("J2 custom text must match the supplied pin order even if the model corrects it", async () => {
  const t = await runCase("custom", id, key, () => stream(j2Call(j2Cases.ready[1])), false,
    j2Cases.reversed[0], "j2");
  assert.ok(!t.passed && !t.reviewSha256 && !t.directory);
});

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

test("review and edit bind board identifiers without consuming part numbers or signal names", () => {
  for (const [request, expected] of [
    ["审查 RevB 的 CAN H/L", "B"], ["复查 X1-C2 的 C15", "C.2"], ["看 C3 版和 C.2 版", "sdio_diff"],
    ["检查 X1-B 的 USB-C 供电", "B"], ["核对 C.2 的 Type-C 5 V 1 A", "C.2"],
    ["复核 Ｒｅｖ．Ｃ３ 的 5 V 降压", "C.3"], ["对比 B 和 D 两版", null], ["看 X1-C.3 和 RevD", null],
    ["核对 C.2A 和 C.3", null], ["对比 X1-C2、X1-C3 和 D 版", null], ["检查 C1、C2、C15", null],
  ]) assert.equal(requestedRevision(request), expected, request);
  for (const [request, expected] of [
    ["改 X1-C2 的 CAN", null], ["改 X1-C3 的 SDIO", null], ["改 RevB 的 CAN", null], ["C.2A 的 C22", null],
    ["改 X1-C2 的 SDIO", "sdio"], ["预览 C.3 的 CAN-H 和 CAN-L", "can"], ["改 CAN H/L 间距", "can"],
    ["改 5 V 转 3.3 V 降压回路", "buck"], ["预览 C1、C2 输入旁路", "bypass"], ["C3 版的晶振 C15", "crystal"],
  ]) assert.equal(requestedOperation(request), expected, request);
});

test("an explicit archive cannot override the previous task", () => {
  const task = "local-parent";
  assert.equal(requestedRevision("看上一步候选的 CAN H/L", task), "candidate");
  assert.equal(requestedRevision("看上一步候选的 RevB", task), null);
  assert.equal(requestedOperation("上一步候选继续改 5 V 降压", task), "buck");
  assert.equal(requestedOperation("上一步候选继续改 X1-C3 的降压", task), null);
  assert.equal(requestedOperation("上一步候选继续改 CAN H/L"), null);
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

test.skipIf(!existsSync(join(root, "native-replay", "X1-C-3-sdio-omp-807abf0020654455957e3d5848285d28", "verification.json")))(
  "X1 opt-in angle review keeps the via coordinates local", async () => {
    const wire = [];
    const trace = await runCase("custom", id, key, (_url, init) => {
      wire.push(JSON.parse(init.body));
      return stream(reviewCall("C.3"));
    }, false, "复查 X1-C.3 的锐角", "x1");
    assert.equal(trace.passed, true, trace.error);
    const hits = trace.angles["C.3"].filter(h => h.layer === 16);
    assert.deepEqual(hits.map(h => [h.net, h.xy_mm, h.angle_deg, h.at_via]), [["ADC_B", [46.9, 29.25], 45, true]]);
    assert.match(trace.answer, /L3 ADC_B.*45°/);
    assert.equal(wire.length, 1);
    assert.doesNotMatch(JSON.stringify(wire), /function_call_output|ADC_B|46\.9|29\.25|xy_mm|native-replay/);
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
    assert.equal(trace.angles, undefined);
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
