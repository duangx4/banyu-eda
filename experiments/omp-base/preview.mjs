import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { type } from "@oh-my-pi/omptype";

export function timingPreview(request) {
  return {
    name: "banyu_preview_555",
    label: "555 周期预览",
    approval: "read",
    strict: true,
    description: "根据存档 BOM 计算 R4 候选。目标不明确时传 null。只读，保留布局和走线。",
    parameters: type({
      targetPeriodSeconds: "number > 0 | null",
      preserveRouting: "true",
      "+": "reject",
    }),
    async execute(_id, { targetPeriodSeconds, preserveRouting }) {
      const result = execFileSync(process.env.BANYU_PYTHON || "python", [
        "-I", "-B", "-X", "utf8", join(import.meta.dir, "preview.py"),
      ], {
        input: JSON.stringify({ schemaVersion: 1, request, targetPeriodSeconds, preserveRouting }),
        encoding: "utf8", timeout: 10000, windowsHide: true,
      });
      const details = JSON.parse(result);
      return { content: [{ type: "text", text: JSON.stringify(details) }], details };
    },
  };
}
