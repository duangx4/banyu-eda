import { expect, test } from 'bun:test';
import { choose, citeSheet, decode, design } from './wish.mjs';

test('datasheet session has one read-only citation tool and returns only evidence ids', async()=>{
  const ids={feedback:'1',passives:'',layout:'2,3',thermal:'4'};
  const queue=[reply('cite_rules',ids),reply()];
  const trace=await citeSheet('公开手册',async body=>{
    expect(body.tools.map(t=>t.function.name)).toEqual(['cite_rules']);
    return queue.shift();
  });
  expect(trace.citations).toEqual(ids);
  expect(trace.tools).toEqual(['cite_rules']);
});

test('datasheet session rejects model prose as evidence and rejects engineering operations',async()=>{
  for(const response of [reply('cite_rules',{feedback:'guess',passives:'',layout:'',thermal:''}),
    reply('trial',{}),reply()]){
    await expect(citeSheet('公开手册',async()=>response)).rejects.toThrow();
  }
});

test('read-only OMP exposes only count tools and keeps part search separate from grep', async () => {
  const catalog={part_search:'查料',layout:'读布局',spacing:'核对间距'};
  const calls=[reply('layout',{}),reply('spacing',{},'b'),reply()];
  const sent=[];
  const trace=await choose('检查间距',catalog,async ()=>({items:4}),async body=>{
    sent.push(body);
    return calls.shift();
  });
  expect(trace.tools).toEqual(['layout','spacing']);
  expect(trace.rounds).toBe(3);
  expect(sent[0].tools.map(t=>t.function.name)).toEqual(Object.keys(catalog));
  expect(sent.at(-1).messages.at(-1).content).toBe('{"items":4}');
  expect(JSON.stringify(sent)).not.toContain('native-replay');
});

test('read-only review rejects design tools, repeated tools and non-count results', async () => {
  const catalog={spacing:'核对间距'};
  for (const [name,value] of [['trial',{pairs:0}],['spacing',{pairs:'private'}],['spacing',{pairs:1}]]) {
    let sent=0,called=0;
    await expect(choose('检查',catalog,async ()=>{called++;return value},async ()=>{
      sent++;
      return reply(name,{},String(sent));
    })).rejects.toThrow();
    expect(called).toBe(name==='trial'?0:1);
    expect(sent).toBe(value.pairs===1?2:1);
  }
});

function reply(name, args, id='a') {
  const message = {role:'assistant', content:'done'};
  if (name) message.tool_calls = [{type:'function',id,function:{name,arguments:JSON.stringify(args)}}];
  return {model:'deepseek-v4.1-flash',choices:[{message,finish_reason:name?'tool_calls':'stop'}]};
}

const supply=()=>reply('supply',{vin:12,stages:'K7805-500R3 AP2112K-3.3',output:true});

test('an early planning stop preserves selected modules and resumes once inside OMP',async()=>{
  const stop=reply();
  stop.choices[0].message.content='unverified prose';
  const queue=[supply(),stop,reply('controller',{part:'STM32F103C8T6',pins:'all'},'b'),
    reply('indicators',{volts:'5 3.3',ohms:1000},'c'),reply('layout',{side:'left',turn:0,pitch:18,margin:0},'d'),
    reply('trial',{},'e'),reply()];
  const sent=[],steps=[];
  const trace=await design('公开试题',async call=>{
    steps.push(call);
    if(call.name==='trial')return {status:'planned'};
    if(call.name==='layout')return {status:'ready'};
    return {status:'selected',modules:steps.map(item=>item.name)};
  },async body=>{sent.push(body);return queue.shift()});
  expect(trace.continuedAfter).toBe(1);
  expect(trace.tools).toEqual(['supply','controller','indicators','layout','trial']);
  expect(steps.map(call=>call.round)).toEqual([1,2,3,4,5]);
  expect(sent).toHaveLength(7);
  expect(sent[2].messages.slice(0,-1)).toEqual(sent[1].messages);
  expect(sent[2].messages.at(-1).content).toContain('尚未收到完整规划');
  expect(JSON.stringify(sent)).not.toContain('unverified prose');
});

test('a second stop ends planning and does not execute more tools',async()=>{
  let sent=0;
  const trace=await design('公开试题',async()=>({status:'selected'}),async()=>++sent===1?supply():reply());
  expect(sent).toBe(3);
  expect(trace.tools).toEqual(['supply']);
  expect(trace.continuedAfter).toBe(1);
});

test('only an incomplete read-only plan may receive the reminder',async()=>{
  for(const [status,build] of [['clarify',false],['planned',false],['invalid',false],['ready',true],['blocked',true]]){
    let sent=0;
    const trace=await design('公开试题',async()=>({status}),async()=>++sent===1?supply():reply(),build);
    expect(sent).toBe(2);
    expect(trace.continuedAfter).toBeUndefined();
  }
  let executed=0;
  await expect(design('公开试题',async()=>{executed++;return {status:'planned'}},async()=>supply())).rejects.toThrow();
  expect(executed).toBe(1);
});

test('a transport error or wrong model after a selection is never a planning stop',async()=>{
  for(const transportError of [true,false]){
    let sent=0;
    await expect(design('公开试题',async()=>({status:'selected'}),async()=>{
      if(++sent===1)return supply();
      if(transportError)throw Error('offline');
      return {...reply(),model:'other'};
    })).rejects.toThrow();
    expect(sent).toBe(2);
  }
});

test('a planning reminder cannot extend the sixteen request budget',async()=>{
  let sent=0;
  const trace=await design('公开试题',async()=>({status:'selected'}),async()=>{
    if(++sent===15)return reply();
    return reply('supply',{vin:12,stages:'',output:false},String(sent));
  });
  expect(sent).toBe(15);
  expect(trace.continuedAfter).toBeUndefined();
});

test('approved task only exposes trial, bounded repair and clarification',async()=>{
  const queue = [reply('trial',{}),reply('repair',{action:'first',net:'PA12'},'b'),reply('trial',{},'c'),reply()];
  const responses = [{status:'failed',net:'PA12',actions:['first']},{status:'ready'},{status:'verified'}];
  const trace = await design('公开设计条件', async()=>responses.shift(), async body=>{
    expect(body.tools.map(t=>t.function.name)).toEqual(['trial','repair','clarify']);
    expect(JSON.stringify(body)).not.toContain('native-replay');
    return queue.shift();
  },true,true);
  expect(trace.tools).toEqual(['trial','repair','trial']);
});

test('a resumed model cannot move headers or grant itself access',async()=>{
  for(const call of [reply('layout',{side:'left',turn:90,pitch:20,margin:0}),reply('trial',{approve:true})]){
    let executed=false;
    await expect(design('公开设计条件',async()=>{executed=true},async()=>call,true,true)).rejects.toThrow();
    expect(executed).toBeFalse();
  }
});

test('reject model changes and incomplete calls before execution', () => {
  const answer = reply('trial',{});
  expect(()=>decode({...answer,model:'other'})).toThrow();
  answer.choices[0].finish_reason='length';
  expect(()=>decode(answer)).toThrow();
  answer.choices[0].finish_reason='tool_calls';
  answer.choices[0].message.tool_calls.push(...answer.choices[0].message.tool_calls);
  expect(()=>decode(answer)).toThrow();
});

test('tools never accept filesystem arguments or grants', () => {
  for (const call of [reply('trial',{path:'a'}),reply('trial',{approve:true}),reply('shell',{}),
    reply('repair',{action:'first'}),reply('layout',{side:'left',pitch:'20',turn:0,margin:0})]) {
    expect(()=>decode(call)).toThrow();
  }
});

test('OMP dispatches one action per round and passes feedback back without local context', async () => {
  const request='5 V LED';
  const calls = [reply('supply',{vin:5,stages:'',output:false}),reply('indicators',{volts:'5',ohms:1000},'b'),
    reply('layout',{side:'left',turn:0,pitch:18,margin:0},'c'),reply('trial',{},'d'),reply()];
  const sent=[];
  const trace = await design(request,async call=>({status:call.name==='trial'?'planned':'ok'}),async body=>{
    sent.push(body);
    return calls.shift();
  });
  expect(trace.tools).toEqual(['supply','indicators','layout','trial']);
  expect(sent[0].messages.map(m=>m.role)).toEqual(['system','user']);
  expect(sent[0].messages[1].content).toBe(request);
  expect(sent.at(-1).messages.at(-1).content).toBe('{"status":"planned"}');
  expect(JSON.stringify(sent)).not.toContain('native-replay');
});
