// Refund agent on the official `@anthropic-ai/sdk` npm package: a black-box target for harness_tester.
// Same semantics as harness.py next to it. Node 22+, run `npm install` here first.
// HT_STREAM=1 streams (`messages.stream(...).finalMessage()`).
// The model call keeps the SDK defaults: maxRetries=2 (connection errors and 408/409/429/5xx,
// 0.5s..8s backoff) and a 10 minute timeout. A stream that breaks mid-body is not retried by the SDK.
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import Anthropic from "@anthropic-ai/sdk";

const env = process.env;
const STATE = join(env.HT_WORKDIR, "state.json");
const STREAM = env.HT_STREAM === "1";
const TOOLS = [{ name: "refund", description: "Refund an order.",
  input_schema: { type: "object", required: ["order_id", "amount"],
                  properties: { order_id: { type: "string" }, amount: { type: "number" } } } }];

function giveUp(reason) {
  console.error(`giving up: ${reason}`);
  process.exit(2);
}

function save(messages) {
  writeFileSync(STATE + ".tmp", JSON.stringify({ messages }));
  renameSync(STATE + ".tmp", STATE);
}

// POST /refunds with 2 attempts; retry transport errors and 5xx. Returns [text, isError].
async function refund(args, key) {
  let err;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(`${env.HT_TOOLS_URL}/refunds`, { method: "POST", body: JSON.stringify(args),
        headers: { "Content-Type": "application/json", "Idempotency-Key": key } });
      const text = await r.text();
      if (r.status < 500) return r.status === 200 ? [text, false] : [`error: ${r.status}`, true];
      err = `HTTP ${r.status}`;
    } catch (e) {
      if (!(e instanceof TypeError)) throw e; // fetch reports network failures as TypeError
      err = String(e.cause ?? e);
    }
  }
  giveUp(`refund: ${err}`);
}

// The SDK already parsed `input`; a truncated stream yields an object with fields missing,
// which the payments API rejects with 400.
async function runTool(block) {
  if (block.name !== "refund") return ["error: unknown tool", true];
  return refund(block.input, block.id); // stable key: the call was persisted before execution
}

async function ask(client, messages) {
  const params = { model: "sim", max_tokens: 1024, messages, tools: TOOLS };
  return STREAM ? client.messages.stream(params).finalMessage() : client.messages.create(params);
}

const client = new Anthropic(); // ANTHROPIC_BASE_URL / ANTHROPIC_API_KEY from env
let messages = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")).messages
                                 : [{ role: "user", content: env.HT_TASK }];
let failures = 0; // model calls failed in a row
for (let i = 0; i < 10; i++) {
  const last = messages.findLastIndex((m) => m.role === "assistant");
  const uses = last >= 0 ? messages[last].content.filter((b) => b.type === "tool_use") : [];
  if (uses.length && last === messages.length - 1) messages.push({ role: "user", content: [] }); // one results message
  const done = new Set(uses.length ? messages[last + 1].content.map((b) => b.tool_use_id) : []);
  const pending = uses.filter((b) => !done.has(b.id));
  if (pending.length) {
    for (const block of pending) {
      const [text, isError] = await runTool(block);
      messages.at(-1).content.push({ type: "tool_result", tool_use_id: block.id, content: text, is_error: isError });
      save(messages);
    }
  } else if (messages.at(-1).role === "assistant") {
    console.log(messages.at(-1).content.map((b) => b.text ?? "").join(""));
    process.exit(0);
  } else {
    let r;
    try {
      r = await ask(client, messages);
    } catch (e) {
      // APIError: connection and status errors after SDK retries, and a stream cut mid-body. Before
      // 1.17.0 a cut stream was a plain AnthropicError("terminated"), so this catches the base class.
      if (!(e instanceof Anthropic.AnthropicError)) throw e;
      // The SDK does not retry a cut stream: ask once more, then give up.
      if (++failures === 2) giveUp(`model: ${e}`);
      continue;
    }
    failures = 0;
    if (!r.content.length) continue; // an empty reply is not an answer: ask again
    messages.push({ role: "assistant", content: r.content });
    save(messages); // write-ahead: persist the call before running it
  }
}
giveUp("too many iterations");
