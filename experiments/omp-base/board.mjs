import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { type } from '@oh-my-pi/omptype';
import { withPreviewSession } from './session.mjs';
import { gatewayModel } from './gateway.mjs';

// Only the host can read a board or build a proposal. Tool replies contain counts only.
export async function choose({ id, request, key, catalog }, inspect, send) {
  const rounds = [], used = new Set();
  const tools = Object.entries(catalog).map(([name, description]) => ({
    name, label: name, description, approval: 'read', strict: true,
    parameters: type({ '+': 'reject' }),
    async execute(_id, args) {
      const round = rounds.at(-1);
      assert.ok(round.status === 'completed' && round.modelReturned === id && !round.invalidToolArguments);
      assert.deepEqual(round.reviewArgs, { name });
      assert.deepEqual(args, {});
      assert.ok(!used.has(name) && rounds.length === used.size + 1);
      used.add(name);
      const counts = await inspect(name);
      assert.ok(Object.values(counts).every(n => Number.isSafeInteger(n) && n >= 0));
      return { content: [{ type: 'text', text: JSON.stringify(counts) }], details: counts };
    },
  }));
  const model = gatewayModel(id, request, key, rounds, tools.map(t => t.name), send);
  await withPreviewSession(model, tools, async session => {
    await session.prompt(request);
    const last = session.state.messages.at(-1);
    const failed = rounds.find(r => r.failure);
    if (failed) throw Error(`Gateway HTTP ${failed.httpStatus} (${failed.failure})`);
    assert.ok(last?.role === 'assistant' && last.stopReason === 'stop', 'Incomplete model response');
    assert.ok(rounds.length === used.size + 1 && !rounds.at(-1).reviewArgs);
    assert.ok(rounds.every(r => r.status === 'completed' && r.modelReturned === id && !r.invalidToolArguments));
  });
  return { model: id, rounds: rounds.length, tools: [...used] };
}

if (import.meta.main) {
  const input = createInterface({ input: process.stdin });
  const lines = input[Symbol.asyncIterator]();
  const read = async () => JSON.parse((await lines.next()).value);
  const timeout = setTimeout(() => process.exit(1), 195_000);
  try {
    const done = await choose(await read(), async name => {
      console.log(JSON.stringify({ name }));
      return read();
    });
    console.log(JSON.stringify({ done }));
  } catch (err) {
    const failure = /^Gateway HTTP \d+ \([a-z-]+\)$/.test(err.message) ? err.message : '模型响应或工具调用未通过验证';
    console.log(JSON.stringify({ failure }));
    process.exitCode = 1;
  } finally {
    clearTimeout(timeout);
    input.close();
  }
}
