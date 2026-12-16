import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

export const root = resolve(import.meta.dir, "../..");
const runs = join(root, "native-replay");
mkdirSync(runs, { recursive: true });
export const cwd = mkdtempSync(join(runs, "omp-preview-"));
// Some SDK modules resolve profile directories at import time.
process.env.PI_CODING_AGENT_DIR = cwd;
const { createAgentSession, Settings, SessionManager, AuthStorage, ModelRegistry } =
  await import("@oh-my-pi/pi-coding-agent");
export const version = JSON.parse(readFileSync(join(import.meta.dir,
  "node_modules/@oh-my-pi/pi-coding-agent/package.json"), "utf8")).version;

export function readCase(file) {
  return JSON.parse(readFileSync(join(root, "cases/555-r4", file), "utf8"));
}

export async function withPreviewSession(model, tool, use) {
  const tools = Array.isArray(tool) ? tool : [tool];
  const names = tools.map(t => t.name);
  const policy = Array.isArray(tool) ? 'board' : tool.name;
  const budget = policy === 'board' ? names.length + 1 : policy === 'banyu_preview_555' ? 2 : 1;
  return withToolSession(model, tools, use, promptFor(policy), budget, 180_000);
}

export async function withToolSession(model, tools, use, systemPrompt, budget, timeout) {
  const names = tools.map(t => t.name);
  const settings = Settings.isolated({ "models.offline": true, "retry.enabled": false });
  const auth = await AuthStorage.create(":memory:");
  // The SDK needs a provider entry. Only the gateway transport handles real credentials.
  auth.keys.setRuntime(model.provider, "banyu-local-transport");
  let session;
  try {
    const modelRegistry = new ModelRegistry(auth, join(cwd, "models.yml"), {
      settings, ignoreLocalModelConfig: true,
      fetch: async () => { throw new Error("Unexpected model discovery request"); },
    });
    let rounds = 0;
    ({ session } = await createAgentSession({
      cwd, agentDir: cwd, settings, modelRegistry, model,
      sessionManager: SessionManager.inMemory(cwd), deadline: Date.now() + timeout,
      assertDispatchModel(active) {
        assert.ok(++rounds <= budget, "Exceeded the preview budget");
        for (const key of ["api", "provider", "baseUrl", "id"]) assert.equal(active[key], model[key]);
      },
      bindProcessState: false, disableModelFallback: true, disableServerSideFallback: true,
      disableExtensionDiscovery: true, enableMCP: false, enableLsp: false, skipPythonPreflight: true,
      noContextFiles: true, skills: [], rules: [], slashCommands: [], promptTemplates: [],
      systemPrompt,
      restrictToolNames: true, toolNames: names, allowRestrictedCustomTools: true,
      customTools: tools,
    }));
    assert.deepEqual(session.getActiveToolNames().toSorted(), names.toSorted());
    assert.deepEqual(session.getAllToolNames().toSorted(), names.toSorted());
    return await use(session);
  } finally {
    await session?.dispose();
    auth.close();
  }
}

export function promptFor(toolName) {
  switch (toolName) {
    case 'board':
      return '你是板语。工程与范围已在本机选定。根据需求从只读检查中选择，每轮只调用一个工具，每项至多一次。只读时仅查所问，要求审板时查全部。布局先读取，移动或旋转先预览再查影响。要求改线时先定位目标，目标直角为零就停止，否则在提出方案前还需要检查回流路径和过孔制造间距。最后用中文简短总结。禁止猜测、批准或写入。';
    case "banyu_preview_j2":
      return "只预览 555 板 J2 侧插测试工况。题面明确给出 PHR-2 两脚网络和 +Y 内壁距 1 脚的毫米数时，按原文调用一次工具，反接也须如实提取。缺参时直接用中文追问线序和外壳尺寸。禁止猜测、批准或写入。";
    case "banyu_preview_pcb":
      return "只选择本机的 PCB 改版预览。明确要求 C22 过孔、输入旁路、SDIO 走线、CAN、降压回路、晶振中的一项时调用一次工具。目标不明确或有多项时直接用中文追问。禁止猜测结果、批准或写入工程。";
    case "banyu_preview_555":
      return "你是板语，只处理保留布局和走线的 555 呼吸灯周期预览。目标明确就调用一次预览工具，目标不明确就追问完整周期的秒数。禁止猜测参数或写入工程。根据工具结果用中文简短回答，给出候选与预测值并等待确认，或解释停止原因。";
    case "banyu_review_x1":
      return "你负责选择本机只读审板任务。明确选择 B、C.2、C.3、两版对照或上一步候选时调用一次工具。B 对 C.2 或默认两版对照选 compare，C.2 对 C.3 选 sdio_diff，上一步候选选 candidate。没有指明版本时用中文追问要看哪一版。禁止猜测结果或声称完成操作。";
    default:
      throw new Error("Unknown Banyu tool");
  }
}
