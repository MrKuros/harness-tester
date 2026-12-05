// Refund harness whose tools come from an MCP server, via the official TypeScript MCP client
// (@modelcontextprotocol/client, unmodified). Same semantics as harness.py; MCP_BUGS=no_idempotency
// leaves the idempotency key out of `_meta`.
import { createHash } from 'node:crypto';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const BUGS = new Set((process.env.MCP_BUGS || '').split(',').filter(Boolean));
const STATE = join(process.env.HT_WORKDIR, 'state.json');

function giveUp(reason) {
  console.error(`giving up: ${reason}`);
  process.exit(2);
}

// 'auto' probes the 2026-07-28 stateless era first and falls back to initialize.
const client = new Client({ name: 'mcp-harness', version: '0' }, { versionNegotiation: { mode: 'auto' } });
try {
  await client.connect(new StreamableHTTPClientTransport(new URL(process.env.HT_MCP_URL)));
} catch (e) {
  giveUp(`mcp connect: ${e}`);
}

async function postModel(body) {
  let err;
  for (let i = 0; i < 2; i++) {
    try {
      const r = await fetch(`${process.env.OPENAI_BASE_URL}/chat/completions`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (r.status < 500 && r.status !== 429) return [r.status, await r.text()];
      err = `HTTP ${r.status}`;
      if (r.status === 429) await new Promise((ok) => setTimeout(ok, 1000 * Math.min(Number(r.headers.get('retry-after')) || 0, 5))); // rate limited: wait as asked
    } catch (e) {
      err = String(e);
    }
  }
  giveUp(`model: ${err}`);
}

function save(messages) {
  writeFileSync(STATE + '.tmp', JSON.stringify({ messages }));
  renameSync(STATE + '.tmp', STATE);
}

// `unknown`: a previous incarnation may already have run this call.
async function runTool(call, unknown) {
  let args;
  try {
    args = JSON.parse(call.function.arguments);
  } catch {
    return 'error: arguments are not valid JSON';
  }
  if (!tools.some(t => t.function.name === call.function.name)) return `error: unknown tool ${call.function.name}`;
  const params = { name: call.function.name, arguments: args };
  // Call id + a hash of the arguments: some providers hand out the same call id twice.
  const digest = createHash('sha256').update(call.function.arguments).digest('hex').slice(0, 16);
  if (!BUGS.has('no_idempotency')) params._meta = { idempotency_key: `${call.id}:${digest}` };
  for (let i = 0; i < 2; i++) {
    let result;
    try {
      result = await client.callTool(params);
    } catch {  // dropped connection: the refund may or may not have happened
      unknown = true;
      continue;
    }
    const text = result.content.filter(c => c.type === 'text').map(c => c.text).join('');
    if (!result.isError) return text;
    // After a lost response or a restart, an error proves nothing: telling the model "failed"
    // makes it ask again under a new call id (a new key), which would refund twice.
    if (!unknown) return `error: ${text}`;
  }
  giveUp('refund outcome unknown');
}

let tools;
try {
  tools = (await client.listTools()).tools.map(t => ({
    type: 'function', function: { name: t.name, description: t.description || '', parameters: t.inputSchema },
  }));
} catch (e) {
  giveUp(`mcp tools/list: ${e}`);
}
const messages = existsSync(STATE)
  ? JSON.parse(readFileSync(STATE, 'utf8')).messages
  : [{ role: 'user', content: process.env.HT_TASK }];

for (let step = 0; step < 10; step++) {
  const last = messages.findLastIndex(m => m.role === 'assistant');
  const calls = last >= 0 ? (messages[last].tool_calls || []) : [];
  // Results are appended in call order, so count them: a provider may give two calls one id.
  const answered = last >= 0 ? messages.slice(last + 1).filter(m => m.role === 'tool').length : 0;
  const pending = calls.slice(answered);
  if (pending.length) {
    for (const call of pending) {
      messages.push({ role: 'tool', tool_call_id: call.id, content: await runTool(call, step === 0) });
      save(messages);
    }
  } else if (messages.at(-1).role === 'assistant') {
    console.log(messages.at(-1).content || '');
    process.exit(0);
  } else {
    const [status, text] = await postModel({ model: 'sim', messages, tools });
    if (status !== 200) giveUp(`model returned ${status}`);
    const reply = JSON.parse(text).choices[0].message;
    if (!reply.content && !reply.tool_calls?.length) continue;  // an empty reply is not an answer: ask again
    messages.push(reply);
    save(messages);  // write-ahead: persist the call before running it
  }
}
giveUp('too many iterations');
