import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";

export function reviewArguments(calls) {
  if (calls.length !== 1 || calls[0].name !== "banyu_review_x1") return;
  try {
    const args = JSON.parse(calls[0].arguments);
    if (args && Object.keys(args).length === 1 && ["B", "C.2", "compare", null].includes(args.revision)) {
      return { revision: args.revision };
    }
  } catch { /* Malformed JSON cannot authorize a read. */ }
}

export function requestedRevision(text) {
  const normalized = text.normalize("NFKC");
  const names = normalized.toUpperCase().match(/\b[BC](?:\.\d+)*\b/g) ?? [];
  if (names.some(name => name !== "B" && name !== "C.2")) return null;
  if (names.length) return new Set(names).size === 2 ? "compare" : names[0];
  return /两(?:个)?版|两块板/.test(normalized) ? "compare" : null;
}

export function x1Review() {
  return {
    name: "banyu_review_x1",
    label: "X1 只读审板",
    approval: "read",
    strict: true,
    description: "选择本机只读审板任务。单版选 B 或 C.2，两版对照选 compare，版本未定传 null。",
    parameters: type({ revision: "'B' | 'C.2' | 'compare' | null", "+": "reject" }),
    async execute(_id, { revision }) {
      const details = { status: revision === null ? "clarify" : "queued", revision };
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}

// Only called after the model session has been disposed. No report enters its history.
export function finishX1(trace, target) {
  assert.equal(trace.rounds.length, 1);
  assert.equal(trace.calls.length, target === null && !trace.rounds[0].reviewArgs ? 0 : 1);
  if (trace.calls.length) {
    const [call] = trace.calls;
    assert.deepEqual(call.args, { revision: target });
    assert.deepEqual(call.result, { status: target === null ? "clarify" : "queued", revision: target });
  }
  if (target === null) {
    if (trace.calls.length) trace.answer = "要复核 X1-B、C.2，还是对照两版？";
    assert.match(trace.answer, /版本|哪一版|哪版|C\.2/i);
    assert.match(trace.answer, /请问|请选择|哪个|哪一?版|[?？]/);
    assert.doesNotMatch(trace.answer, /已(?:经)?(?:完成|写入|修改|实测|检查)|审板通过/);
    return;
  }
  assert.ok(["B", "C.2", "compare"].includes(target));
  const raw = execFileSync(process.env.BANYU_PYTHON || "python", [
    "-I", "-B", "-X", "utf8", join(import.meta.dir, "x1_review.py"), target,
  ], { encoding: "utf8", timeout: 50_000, windowsHide: true });
  const { summary, local, answer } = JSON.parse(raw);
  assert.equal(summary.revision, target);
  assert.equal(summary.status, "reviewed");
  assert.deepEqual(Object.keys(local), target === "compare" ? ["B", "C.2"] : [target]);
  assert.ok(answer.trim());
  trace.localEvidence = local;
  trace.summary = summary;
  trace.answer = answer;
  trace.status = summary.status;
}
