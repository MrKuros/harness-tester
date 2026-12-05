// Refund agent on the official `openai` npm SDK: a black-box target for harness_tester.
// Same semantics as harness.py next to it. Node 22+, run `npm install` here first.
// The model call keeps the SDK defaults: maxRetries=2 (retries connection errors and
// 408/409/429/5xx with 0.5s..8s backoff) and a 10 minute timeout.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import OpenAI from "openai";

const env = process.env;
const STATE = join(env.HT_WORKDIR, "state.json");
const API = env.OAI_API ?? "chat"; // chat | responses
const STREAM = env.OAI_STREAM === "1";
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
  // Stable key: the call was persisted before execution. The arguments are part of it because
  // some providers hand out the same call id twice.
  const digest = createHash("sha256").update(call.function.arguments).digest("hex").slice(0, 16);
  return refund(args, `${call.id}:${digest}`);
}

// Responses API: state stays in chat shape and is converted to input items per call.
async function responses(messages) {
  const input = messages.flatMap((m) => m.role === "tool"
    ? [{ type: "function_call_output", call_id: m.tool_call_id, output: m.content }]
    : [...(m.content ? [{ role: m.role, content: m.content }] : []),
       ...(m.tool_calls ?? []).map((c) => ({ type: "function_call", call_id: c.id, name: c.function.name,
                                             arguments: c.function.arguments }))]);
  const params = { model: "sim", input, tools: TOOLS.map((t) => ({ type: "function", ...t.function })) };
  const r = STREAM ? await client.responses.stream(params).finalResponse() : await client.responses.create(params);
  const calls = r.output.filter((o) => o.type === "function_call")
    .map((o) => ({ id: o.call_id, type: "function", function: { name: o.name, arguments: o.arguments } }));
  return { role: "assistant", content: r.output_text || null, ...(calls.length ? { tool_calls: calls } : {}) };
}

async function model(messages) {
  if (API === "responses") return responses(messages);
  const params = { model: "sim", messages, tools: TOOLS };
  const r = STREAM ? await client.chat.completions.stream(params).finalChatCompletion()
                   : await client.chat.completions.create(params);
  const { content, tool_calls } = r.choices[0].message; // drop helper-only fields such as `parsed`
  return { role: "assistant", content, ...(tool_calls?.length ? { tool_calls } : {}) };
}

const client = new OpenAI(); // OPENAI_BASE_URL / OPENAI_API_KEY from env
let messages = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")).messages
                                 : [{ role: "user", content: env.HT_TASK }];
let failures = 0; // model calls failed in a row
for (let i = 0; i < 10; i++) {
  const last = messages.findLastIndex((m) => m.role === "assistant");
  const calls = last >= 0 ? messages[last].tool_calls ?? [] : [];
  // Results are appended in call order, so count them: a provider may give two calls one id.
  const answered = last >= 0 ? messages.slice(last + 1).filter((m) => m.role === "tool").length : 0;
  const pending = calls.slice(answered);
  if (pending.length) {
    for (const call of pending) {
      messages.push({ role: "tool", tool_call_id: call.id, content: await runTool(call) });
      save(messages);
    }
  } else if (messages.at(-1).role === "assistant") {
    console.log(messages.at(-1).content ?? "");
    process.exit(0);
  } else {
    let reply;
    try {
      reply = await model(messages);
    } catch (e) {
      // APIError: connection and status errors, after SDK retries. A stream dropped mid-body is not
      // retried, and the stream helpers report it as a bare OpenAIError("terminated"), so catch the base.
      if (!(e instanceof OpenAI.OpenAIError)) throw e;
      if (++failures === 2) giveUp(`model: ${e}`); // ask once more, then give up
      continue;
    }
    failures = 0;
    if (!reply.content && !reply.tool_calls?.length) continue; // an empty reply is not an answer: ask again
    messages.push(reply);
    save(messages); // write-ahead: persist the call before running it
  }
}
giveUp("too many iterations");
