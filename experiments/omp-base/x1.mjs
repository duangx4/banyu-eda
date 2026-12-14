import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";

const selections = { B: ["B"], "C.2": ["C.2"], "C.3": ["C.3"], compare: ["B", "C.2"],
  sdio_diff: ["C.2", "C.3"], candidate: null };

export function reviewArguments(calls) {
  if (calls.length !== 1 || calls[0].name !== "banyu_review_x1") return;
  try {
    const args = JSON.parse(calls[0].arguments);
    if (args && Object.keys(args).length === 1 && [...Object.keys(selections), null].includes(args.revision)) {
      return { revision: args.revision };
    }
  } catch { /* Malformed JSON cannot authorize a read. */ }
}

export function boardRevisions(text) {
  const input = text.normalize("NFKC").toUpperCase()
    .replace(/\bCAN[\s_-]*[HL](?:\s*[/、和与]\s*[HL])?\b/g, " ")
    .replace(/\b(?:USB|TYPE)[\s_-]*[ABC]\b/g, " ")
    .replace(/(?<!\.)\b\d+(?:\.\d+)?\s*[VA]\b/g, " ");
  // Compact C2 is a component unless a board prefix or version marker qualifies it.
  const labels = /(?:\bREV(?:ISION)?[.\s-]*|\bX1\s*[-_]\s*|版本\s*)([A-Z]\d*(?:\.\w+)*)\b|\b([A-Z]\d+)(?=\s*版)|\b([A-Z](?:\.\w+)*)\b/g;
  const names = new Set();
  for (const [, prefixed, suffixed, bare] of input.matchAll(labels)) {
    names.add((prefixed ?? suffixed ?? bare).replace(/^([A-Z])(\d)/, "$1.$2"));
  }
  return [...names];
}

export function requestedRevision(text, fromTask) {
  const normalized = text.normalize("NFKC");
  const names = boardRevisions(normalized);
  if (/候选|上一版|上一步|刚生成/.test(normalized)) return fromTask && !names.length ? "candidate" : null;
  if (fromTask) return null;
  if (names.length) return Object.keys(selections).find(k => selections[k]?.length === names.length &&
    names.every(n => selections[k].includes(n))) ?? null;
  return /两(?:个)?版|两块板/.test(normalized) ? "compare" : null;
}

export function x1Review() {
  return {
    name: "banyu_review_x1",
    label: "X1 只读审板",
    approval: "read",
    strict: true,
    description: "本机只读。单版 B、C.2、C.3，B 和 C.2 对照 compare，C.2 和 C.3 对照 sdio_diff，上一步候选 candidate，未定传 null。",
    parameters: type({ revision: "'B' | 'C.2' | 'C.3' | 'compare' | 'sdio_diff' | 'candidate' | null", "+": "reject" }),
    async execute(_id, { revision }) {
      const details = { status: revision === null ? "clarify" : "queued", revision };
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}

// Only called after the model session has been disposed. No report enters its history.
export function finishX1(trace, target, fromTask) {
  assert.equal(trace.rounds.length, 1);
  assert.equal(trace.calls.length, target === null && !trace.rounds[0].reviewArgs ? 0 : 1);
  if (trace.calls.length) {
    const [call] = trace.calls;
    assert.deepEqual(call.args, { revision: target });
    assert.deepEqual(call.result, { status: target === null ? "clarify" : "queued", revision: target });
  }
  if (target === null) {
    if (trace.calls.length) trace.answer = "要复核 X1-B、C.2、C.3，还是对照两版？";
    assert.match(trace.answer, /版本|哪一版|哪版|C\.2/i);
    assert.match(trace.answer, /请问|请选择|哪个|哪一?版|[?？]/);
    assert.doesNotMatch(trace.answer, /已(?:经)?(?:完成|写入|修改|实测|检查)|审板通过/);
    return;
  }
  assert.ok(Object.hasOwn(selections, target));
  assert.equal(target === "candidate", Boolean(fromTask));
  const anglesRequested = /锐角|夹角|尖角|折返|acute angle/i.test(trace.request);
  const raw = execFileSync(process.env.BANYU_PYTHON || "python", [
    "-I", "-B", "-X", "utf8", join(import.meta.dir, "x1_review.py"), target,
    ...(fromTask ? ["--from-task", fromTask] : []), ...(anglesRequested ? ["--angles"] : []),
  ], { encoding: "utf8", timeout: 50_000, windowsHide: true });
  const { summary, local, answer, angles } = JSON.parse(raw);
  assert.equal(summary.revision, target);
  assert.equal(summary.status, "reviewed");
  if (fromTask) assert.ok(summary.comparison && Object.keys(local).length === 2);
  else assert.deepEqual(Object.keys(local), selections[target]);
  assert.ok(answer.trim());
  trace.localEvidence = local;
  if (anglesRequested) {
    assert.deepEqual(Object.keys(angles), Object.keys(local));
    trace.angles = angles;
  }
  trace.summary = summary;
  trace.answer = answer;
  trace.status = summary.status;
}
