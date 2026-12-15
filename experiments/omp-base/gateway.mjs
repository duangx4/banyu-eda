import assert from "node:assert/strict";
import { registerCustomApi } from "@oh-my-pi/pi-ai";
import { streamOpenAIResponses } from "@oh-my-pi/pi-ai/providers/openai-responses";
import { classifyModel } from "@oh-my-pi/pi-catalog/compat/taxonomy";
import { promptFor } from "./session.mjs";
import { reviewArguments } from "./x1.mjs";
import { pcbArguments } from "./pcb.mjs";
import { j2Arguments } from "./j2.mjs";

const baseUrl = "https://platform.lantian.pro/v1";
const provider = "banyu-gateway";
const api = "banyu-responses";

async function failureCategory(response) {
  const type = response.headers.get("content-type") || "";
  if (!type.includes("json")) {
    await response.body?.cancel();
    return type.includes("html") ? "html" : "unexpected-response";
  }
  const data = await response.json().catch(() => null);
  const detail = JSON.stringify([data?.error, data?.message, data?.code]);
  if (/subscription|订阅|套餐/i.test(detail)) return "subscription";
  if (/balance|quota|budget|credit|余额|额度|欠费|用量/i.test(detail)) return "quota";
  if (/expired|expiration|过期/i.test(detail)) return "expired";
  if (/verification|实名|身份验证/i.test(detail)) return "verification-required";
  if (/group|分组|用户组/i.test(detail)) {
    if (/client|客户端|only.*codex|codex.*only/i.test(detail)) return "group-client-restriction";
    if (/disabled|inactive|停用|禁用|未启用/i.test(detail)) return "group-disabled";
    if (/unbound|not (?:bound|assigned)|no group|未绑定|未分配/i.test(detail)) return "group-unassigned";
    if (/model|模型/i.test(detail)) return "group-model-access";
    return "group-access";
  }
  if (/account|user.disabled|账户|账号|用户已禁用/i.test(detail)) return "account-access";
  if (/client|客户端/i.test(detail)) return "client-access";
  if (/api.key|密钥|令牌/i.test(detail)) return "key-access";
  if (/model|模型/i.test(detail)) return "model-access";
  if (/invalid.*key|unauthorized|认证/i.test(detail)) return "authentication";
  if (/forbidden|denied|permission|disabled|禁止|禁用|权限/i.test(detail)) return "access-denied";
  return "gateway-error";
}

export function gatewayModel(id, request, key, rounds, toolName, send = fetch) {
  const board = Array.isArray(toolName);
  const names = board ? toolName : [toolName];
  const systemPrompt = promptFor(board ? 'board' : toolName);
  const parseSelection = board ? calls => {
    if (calls.length !== 1 || !names.includes(calls[0].name)) return;
    try {
      const args = JSON.parse(calls[0].arguments);
      if (JSON.stringify(args) === '{}') return { name: calls[0].name };
    } catch { /* Fail closed on invalid JSON. */ }
  } : { banyu_review_x1: reviewArguments, banyu_preview_pcb: pcbArguments,
    banyu_preview_j2: j2Arguments }[toolName];
  assert.match(id, /^gpt-[0-9][a-z0-9._-]{0,59}$/);
  assert.ok(key && !/\s/.test(key));
  const model = {
    id, name: id, api, provider, baseUrl, identity: classifyModel(provider, id, { lenient: true }),
    compat: {}, reasoning: false, input: ["text"], contextWindow: 32_768, maxTokens: 1024,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
  };
  // One sequential benchmark session at a time. Reuse OMP's Responses serializer and SSE parser.
  registerCustomApi(api, (active, context, options) => {
    assert.equal(active.id, id);
    assert.ok(rounds.length < (board ? names.length + 1 : parseSelection ? 1 : 2));
    const previous = rounds.at(-1);
    if (previous) assert.equal(previous.modelReturned, id);
    const round = { httpStatus: null, modelReturned: null };
    rounds.push(round);
    const history = context.messages.filter(m => m.role === "assistant" || m.role === "toolResult");
    assert.ok(!history.some(m => m.isError), "Tool execution failed");
    // Exclude SDK date, local working directory and project reminders from the wire.
    const messages = [{ role: "user", content: request, timestamp: Date.now() }, ...history];
    const emitted = [];
    let sent = false;
    return streamOpenAIResponses({ ...model, api: "openai-responses" },
      { systemPrompt, messages, tools: context.tools }, {
        apiKey: "banyu-local-transport", signal: options?.signal,
        preferWebsockets: false, statefulResponses: false,
        streamFirstEventTimeoutMs: 60_000, streamIdleTimeoutMs: 45_000,
        maxTokens: model.maxTokens, maxTokensExplicit: true,
        async fetch(url, init) {
          assert.equal(String(url), `${baseUrl}/responses`);
          assert.equal(init.method, "POST");
          assert.ok(!sent, "No transport retries allowed");
          sent = true;
          const body = JSON.parse(init.body);
          assert.equal(body.model, id);
          assert.equal(body.stream, true);
          assert.equal(body.store, false);
          assert.equal(body.max_output_tokens, model.maxTokens);
          round.tools = body.tools.map(t => t.name);
          assert.deepEqual(round.tools.toSorted(), names.toSorted());
          if (parseSelection && !board) {
            assert.deepEqual(body.input, [{ role: "user", content: [{ type: "input_text", text: request }] }]);
          }
          const outputs = body.input.filter(item => item.type === "function_call_output");
          assert.equal(outputs.length, rounds.length - 1);
          if (previous) {
            const calls = body.input.filter(item => item.type === "function_call");
            const results = history.filter(item => item.role === 'toolResult');
            assert.equal(calls.length, outputs.length);
            for (const [i, call] of calls.entries()) {
              assert.equal(call.name, board ? rounds[i].reviewArgs.name : toolName);
              assert.equal(outputs[i].call_id, call.call_id);
              assert.equal(outputs[i].output, results[i].content[0].text);
            }
            round.resultReturned = true;
          }
          const response = await send(url, {
            method: "POST", body: init.body, signal: init.signal, redirect: "error",
            headers: { "Content-Type": "application/json", Accept: "text/event-stream", Authorization: `Bearer ${key}` },
          });
          round.httpStatus = response.status;
          if (response.status !== 200 || !response.headers.get("content-type")?.includes("text/event-stream")) {
            round.failure = await failureCategory(response);
            // Report a terminal HTTP error to OMP without propagating the raw body or retrying it.
            return new Response(`Gateway HTTP ${response.status} (${round.failure})`, {
              status: response.status >= 400 ? response.status : 502,
              headers: { "x-should-retry": "false" },
            });
          }
          return response;
        },
        onSseEvent(event) {
          if (parseSelection && event.event === "response.output_item.done") {
            const { item } = JSON.parse(event.data);
            if (item?.type === "function_call") emitted.push(item);
          }
          if (event.event !== "response.completed") return;
          const { response } = JSON.parse(event.data);
          // OMP can strip undeclared fields before dispatch. Check the original call first.
          if (parseSelection) {
            const calls = response.output?.filter(item => item.type === "function_call") ?? [];
            if (calls.length || emitted.length) {
              const args = parseSelection(calls.length ? calls : emitted);
              if (!args || (emitted.length && JSON.stringify(parseSelection(emitted)) !== JSON.stringify(args))) {
                round.invalidToolArguments = true;
                return;
              }
              round.reviewArgs = args;
            }
          }
          round.modelReturned = response.model ?? null;
          round.status = response.status;
          round.inputTokens = response.usage?.input_tokens;
          round.outputTokens = response.usage?.output_tokens;
        },
      });
  }, provider);
  return model;
}
