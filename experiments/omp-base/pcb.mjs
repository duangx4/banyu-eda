import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";
import { boardRevisions } from "./x1.mjs";

const revisions = { c22: "C", bypass: "C.1", sdio: "C.2", can: "C.3", buck: "C.3", crystal: "C.3" };

export function pcbArguments(calls) {
  if (calls.length !== 1 || calls[0].name !== "banyu_preview_pcb") return;
  try {
    const args = JSON.parse(calls[0].arguments);
    if (args && Object.keys(args).length === 1 && [...Object.keys(revisions), null].includes(args.operation)) {
      return { operation: args.operation };
    }
  } catch { /* Reject malformed calls before SDK normalization. */ }
}

export function requestedOperation(text, fromTask) {
  const input = text.normalize("NFKC").toUpperCase();
  const options = [
    ["c22", /\bC22\b/], ["bypass", /旁路|输入去耦|\bBYPASS\b/], ["sdio", /\bSDIO\b|SD\s*卡/],
    ["can", /\bCAN(?:_[HL])?\b/], ["buck", /降压|\bBUCK\b|续流|电源主干/], ["crystal", /晶振|\bHSE\b/],
  ].filter(([, pattern]) => pattern.test(input));
  if (options.length !== 1 || /只读|别改|不要改|禁止改|直接写|覆盖/.test(input)) return null;
  if (!fromTask && /上一版|上一步|刚生成|候选|继续/.test(input)) return null;
  const operation = options[0][0];
  const named = boardRevisions(input);
  if (fromTask ? named.length : named.some(revision => revision !== revisions[operation])) return null;
  return operation;
}

export function pcbPreview() {
  return {
    name: "banyu_preview_pcb", label: "PCB 改版预览", approval: "read", strict: true,
    description: "选择一项预览。C22 过孔选 c22，输入旁路选 bypass，SDIO 走线选 sdio，CAN 选 can，降压回路选 buck，晶振选 crystal。不明确选 null。",
    parameters: type({ operation: "'c22' | 'bypass' | 'sdio' | 'can' | 'buck' | 'crystal' | null", "+": "reject" }),
    async execute(_id, { operation }) {
      const details = { status: operation === null ? "clarify" : "queued", operation };
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}

// Build the actual plan only after the model has disconnected.
export function finishPCB(trace, target, directory, fromTask) {
  assert.equal(trace.calls.length, target === null && !trace.rounds[0].reviewArgs ? 0 : 1);
  if (target === null) {
    if (!trace.calls.length) assert.match(trace.answer, /[?？]|请选择|哪一项/);
    trace.status = "clarify";
    trace.answer = "请指定一项预览。可选 C22、输入旁路、SDIO、CAN、降压回路或晶振。继续改版需在本机指定上一步任务。";
    return;
  }
  assert.deepEqual(trace.calls[0].args, { operation: target });
  assert.deepEqual(trace.calls[0].result, { status: "queued", operation: target });
  const raw = execFileSync(process.env.BANYU_PYTHON || "python", [
    "-I", "-B", "-X", "utf8", join(import.meta.dir, "pcb_review.py"), directory, "--preview", target,
    ...(fromTask ? ["--from-task", fromTask] : []),
  ], { input: JSON.stringify(trace.request), encoding: "utf8", timeout: 50_000, windowsHide: true });
  const { status, preview, answer, reviewSha256 } = JSON.parse(raw);
  assert.equal(status, "awaiting_confirmation");
  assert.equal(preview.operation, target);
  if (!fromTask) assert.equal(preview.revision, revisions[target]);
  else assert.ok(preview.parentTask);
  assert.match(reviewSha256, /^[a-f0-9]{64}$/);
  Object.assign(trace, { status, answer, directory, reviewSha256, localEvidence: preview });
}
