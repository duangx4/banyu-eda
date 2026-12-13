import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";

export function editorEvidence(directory, status) {
  if (!directory) return;
  if (!["awaiting_confirmation", "blocked"].includes(status)) {
    assert.ok(!existsSync(directory));
    return;
  }
  const info = JSON.parse(readFileSync(join(directory, "preview.json"), "utf8"));
  assert.equal(info.stage, status);
  assert.equal(info.baselineUnchanged, true);
  assert.equal(info.sessions.length, 1);
  assert.equal(info.sessions[0].closed, true);
  assert.ok(!existsSync(join(directory, "v2")));
  for (const file of ["review.json", "plan.json"]) {
    assert.equal(existsSync(join(directory, file)), status === "awaiting_confirmation");
  }
  return { version: info.doctor.bridgeVersion, stage: info.stage,
    baselineUnchanged: info.baselineUnchanged, reviewSha256: info.reviewSha256 };
}

export function timingPreview(request, directory) {
  return {
    name: "banyu_preview_555",
    label: "555 周期预览",
    approval: "read",
    strict: true,
    description: "根据工程 BOM 计算 R4 候选。目标不明确时传 null。只读，保留布局和走线。",
    parameters: type({
      targetPeriodSeconds: "number > 0 | null",
      preserveRouting: "true",
      "+": "reject",
    }),
    async execute(_id, { targetPeriodSeconds, preserveRouting }) {
      const result = execFileSync(process.env.BANYU_PYTHON || "python", [
        "-I", "-B", "-X", "utf8", join(import.meta.dir, "preview.py"),
        ...(directory ? [directory] : []),
      ], {
        input: JSON.stringify({ schemaVersion: 1, request, targetPeriodSeconds, preserveRouting }),
        encoding: "utf8", timeout: directory ? 155_000 : 10_000, windowsHide: true,
      });
      const details = JSON.parse(result);
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}
