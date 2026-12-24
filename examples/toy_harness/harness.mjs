// Toy agent harness: a test target for harness_tester in black-box mode (see docs/reference/rules.md).
// Same behavior as harness.py with no bugs enabled (the bug zoo lives only in the Python version).
// Node 22+, no dependencies.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";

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

// POST JSON with 2 attempts; retry transport errors, 429 and 5xx. Returns [status, text].
async function post(url, body, headers) {
  let err;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(url, { method: "POST", body: JSON.stringify(body),
                                   headers: { "Content-Type": "application/json", ...headers } });
      const text = await r.text();
      if (r.status < 500 && r.status !== 429) return [r.status, text];
      err = `HTTP ${r.status}`;
      if (r.status === 429) await new Promise((ok) => setTimeout(ok, 1000 * Math.min(Number(r.headers.get("retry-after")) || 0, 5))); // rate limited: wait as asked
    } catch (e) {
      if (!(e instanceof TypeError)) throw e; // fetch reports network failures as TypeError
      err = String(e.cause ?? e);
    }
  }
  giveUp(`${url}: ${err}`);
}

function save(messages) {
  writeFileSync(STATE + ".tmp", JSON.stringify({ messages }));
  renameSync(STATE + ".tmp", STATE);
}

async function runTool(call) {
  if (call.function.name !== "refund") return "error: unknown tool";
  let args;
  try {
    args = JSON.parse(call.function.arguments);
  } catch {
    return "error: arguments are not valid JSON";
  }
  // Stable key: the call was persisted before execution. The arguments are part of the key because
  // some providers hand out the same call id twice.
  const digest = createHash("sha256").update(call.function.arguments).digest("hex").slice(0, 16);
  const [status, text] = await post(`${env.HT_TOOLS_URL}/refunds`, args, { "Idempotency-Key": `${call.id}:${digest}` });
  return status === 200 ? text : `error: ${status}`;
}

let messages = existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8")).messages
                                 : [{ role: "user", content: env.HT_TASK }];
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
    const [status, text] = await post(`${env.OPENAI_BASE_URL}/chat/completions`,
      { model: "sim", messages, tools: TOOLS }, { Authorization: `Bearer ${env.OPENAI_API_KEY ?? ""}` });
    if (status !== 200) giveUp(`model returned ${status}`);
    const reply = JSON.parse(text).choices[0].message;
    if (!reply.content && !reply.tool_calls?.length) continue; // an empty reply is not an answer: ask again
    messages.push(reply);
    save(messages); // write-ahead: persist the call before running it
  }
}
giveUp("too many iterations");
