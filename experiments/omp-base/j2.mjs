import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";

export function j2Arguments(calls) {
  if (calls.length !== 1 || calls[0].name !== "banyu_preview_j2") return;
  try {
    const args = JSON.parse(calls[0].arguments);
    if (Object.keys(args).length === 3 && [args.pin1, args.pin2].every(n => ["GND", "BAT"].includes(n)) &&
        Number.isFinite(args.wallYmm) && args.wallYmm >= 0) {
      return { pin1: args.pin1, pin2: args.pin2, wallYmm: args.wallYmm };
    }
  } catch { /* Check the raw fields before the SDK can normalize them. */ }
}

export function j2Preview() {
  return {
    name: "banyu_preview_j2", label: "J2 侧插预检", approval: "read", strict: true,
    description: "提取 PHR-2 测试线束两脚的原始网络和 +Y 内壁距 1 脚的毫米数。保留用户给出的针序。缺项时追问。",
    parameters: type({ pin1: "'BAT' | 'GND'", pin2: "'BAT' | 'GND'", wallYmm: "number >= 0", "+": "reject" }),
    async execute() {
      const details = { status: "queued" };
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}

// The model session ends before the host reads either netlist or creates a review.
export function finishJ2(trace, directory) {
  const [call] = trace.calls;
  if (call) assert.deepEqual(call.result, { status: "queued" });
  else {
    assert.match(trace.answer, /针序|线序|极性|引脚|脚位|脚|正负|PIN/i);
    assert.match(trace.answer, /内壁|外壳|净空|插拔/);
    assert.doesNotMatch(trace.answer, /已(?:经)?(?:完成|写入|确认|通过|改好)/);
    trace.clarification = trace.answer;
  }
  const raw = execFileSync(process.env.BANYU_PYTHON || "python", [
    "-I", "-B", "-X", "utf8", join(import.meta.dir, "j2_review.py"), directory, "--preview",
  ], { input: JSON.stringify({ request: trace.request, args: call?.args ?? null }),
    encoding: "utf8", timeout: 15_000, windowsHide: true, stdio: "pipe" });
  const { status, answer, preview, reviewSha256 } = JSON.parse(raw);
  if (status === "awaiting_confirmation") {
    assert.match(reviewSha256, /^[a-f0-9]{64}$/);
    Object.assign(trace, { directory, reviewSha256 });
  } else assert.ok(["blocked", "clarify"].includes(status) && !reviewSha256);
  Object.assign(trace, { status, answer, localEvidence: preview });
}
