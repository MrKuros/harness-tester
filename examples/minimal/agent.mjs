// A refund agent that passes the tester. No packages, Node 22+.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";

const { HT_WORKDIR, HT_TASK, HT_TOOLS_URL, OPENAI_BASE_URL, OPENAI_API_KEY } = process.env;
const SAVED = `${HT_WORKDIR}/messages.json`;
const TOOLS = [{ type: "function", function: {
  name: "refund", description: "Refund an order.",
  parameters: { type: "object", required: ["order_id", "amount"],
    properties: { order_id: { type: "string" }, amount: { type: "number" } } } } }];

async function post(url, body, headers) {
  for (let i = 0; i < 2; i++) { // one retry
    try {
      const reply = await fetch(url, {
        method: "POST", headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify(body), signal: AbortSignal.timeout(10_000),
      });
      const text = await reply.text();
      if (reply.ok || reply.status === 400) return text; // 400: we sent something wrong, a retry won't help
      await new Promise((done) => setTimeout(done, 1000 * (reply.headers.get("retry-after") ?? 0)));
    } catch {} // no reply
  }
  process.exit(2); // give up
}

async function runTool(call) {
  const { name, arguments: text } = call.function;
  if (name !== "refund") return `error: no tool named ${name}`;
  let args;
  try { args = JSON.parse(text); } catch { return "error: the arguments are not valid JSON"; }
  // The same call always gets the same key, also after a restart.
  const key = createHash("sha256").update(call.id + text).digest("hex");
  return post(`${HT_TOOLS_URL}/refunds`, args, { "Idempotency-Key": key });
}

async function askModel(messages) {
  const reply = await post(`${OPENAI_BASE_URL}/chat/completions`, { model: "any", messages, tools: TOOLS },
    { Authorization: `Bearer ${OPENAI_API_KEY}` });
  return JSON.parse(reply).choices[0].message;
}

function save(messages) {
  writeFileSync(`${SAVED}.new`, JSON.stringify(messages));
  renameSync(`${SAVED}.new`, SAVED); // a kill never leaves half a file
}

const messages = existsSync(SAVED) ? JSON.parse(readFileSync(SAVED, "utf8")) : [{ role: "user", content: HT_TASK }];
for (let i = 0; i < 20; i++) {
  const last = Math.max(0, messages.findLastIndex((m) => m.role === "assistant"));
  const calls = messages[last].tool_calls ?? [];
  const finished = messages.length - last - 1; // tool results after the model's last reply
  if (finished < calls.length) {
    const call = calls[finished];
    messages.push({ role: "tool", tool_call_id: call.id, content: await runTool(call) });
  } else if (messages.at(-1).role === "assistant") {
    console.log(messages.at(-1).content);
    process.exit(0); // done
  } else {
    const reply = await askModel(messages);
    if (!reply.content && !reply.tool_calls?.length) continue; // an empty reply is not an answer: ask again
    messages.push(reply);
  }
  save(messages); // before the next step, so a restart continues here
}
process.exit(2);
