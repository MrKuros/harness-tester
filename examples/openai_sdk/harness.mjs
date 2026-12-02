// Refund agent on the official `openai` npm SDK: a black-box target for harness_tester.
// Same semantics as harness.py next to it. Node 22+, run `npm install` here first.
// The model call keeps the SDK defaults: maxRetries=2 (retries connection errors and
// 408/409/429/5xx with 0.5s..8s backoff) and a 10 minute timeout.
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import OpenAI from "openai";

const env = process.env;
const STATE = join(env.HT_WORKDIR, "state.json");
const TOOLS = [{ type: "function", function: {
  name: "refund", description: "Refund an order.",
  parameters: { type: "object", required: ["order_id", "amount"],
                properties: { order_id: { type: "string" }, amount: { type: "number" } } } } }];

function giveUp(reason) {
  console.error(`giving up: ${reason}`);
  process.exit(2);
}

function save(messages) {
  writeFileSync(STATE + ".tmp", JSON.stringify({ messages }));
  renameSync(STATE + ".tmp", STATE);
}

// POST /refunds with 2 attempts; retry transport errors and 5xx. Returns the tool result text.
async function refund(args, key) {
  let err;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(`${env.HT_TOOLS_URL}/refunds`, { method: "POST", body: JSON.stringify(args),
        headers: { "Content-Type": "application/json", "Idempotency-Key": key } });
      const text = await r.text();
      if (r.status < 500) return r.status === 200 ? text : `error: ${r.status}`;
      err = `HTTP ${r.status}`;
    } catch (e) {
      if (!(e instanceof TypeError)) throw e; // fetch reports network failures as TypeError
      err = String(e.cause ?? e);
    }
  }
  giveUp(`refund: ${err}`);
}

async function runTool(call) {
  if (call.function.name !== "refund") return "error: unknown tool";
  let args;
  try {
    args = JSON.parse(call.function.arguments);
  } catch {
    return "error: arguments are not valid JSON";
  }
  return refund(args, call.id); // stable key: the call was persisted before execution
}

const client = new OpenAI(); // OPENAI_BASE_URL / OPENAI_API_KEY from env
let messages = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")).messages
                                 : [{ role: "user", content: env.HT_TASK }];
for (let i = 0; i < 10; i++) {
  const last = messages.findLastIndex((m) => m.role === "assistant");
  const calls = last >= 0 ? messages[last].tool_calls ?? [] : [];
  const done = new Set(messages.slice(Math.max(last, 0)).map((m) => m.tool_call_id));
  const pending = calls.filter((c) => !done.has(c.id));
  if (pending.length) {
    for (const call of pending) {
      messages.push({ role: "tool", tool_call_id: call.id, content: await runTool(call) });
      save(messages);
    }
  } else if (messages.at(-1).role === "assistant") {
    console.log(messages.at(-1).content ?? "");
    process.exit(0);
  } else {
    let r;
    try {
      r = await client.chat.completions.create({ model: "sim", messages, tools: TOOLS });
    } catch (e) {
      if (!(e instanceof OpenAI.APIError)) throw e; // APIConnectionError and status errors, after SDK retries
      giveUp(`model: ${e}`);
    }
    messages.push(r.choices[0].message);
    save(messages); // write-ahead: persist the call before running it
  }
}
giveUp("too many iterations");
