// Refund agent on the OpenAI Agents SDK for JavaScript (`@openai/agents`): a black-box target.
// Same task as examples/openai_sdk/agents_harness.py. Node 22+, run `npm install` here first.
//
// Uses the framework's own pieces: `Agent`, `run` (Responses API by default), a `tool()` with zod
// parameters, and a `Session` for persistence across kills. The JS SDK ships no file or database
// session, only `MemorySession`, so `FileSession` below implements the documented `Session`
// interface with a JSON file in $HT_WORKDIR. Idempotency-Key = tool call id.
// AGENTS_STREAM=1 runs with { stream: true }. AGENTS_TOOL_ERRORS=default: the tool tries once and
// throws on a 5xx or transport error, so the SDK's default errorFunction answers the model.
// AGENTS_SAVE_POINTS=1 makes every session write a save point (docs/reference/rules.md#save-points).
// AGENTS_TOOL_NOT_FOUND=return_error_to_model: an unknown tool name goes back to the model instead of
// ending the run (the `toolNotFoundBehavior` run option; the default is "raise_error").
// Exit 0 = done, 2 = gave up.
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { Agent, AgentsError, run, setTracingDisabled, tool } from "@openai/agents";
import OpenAI from "openai";
import { z } from "zod";
import { savePoint as markedSave } from "../../src/harness_tester/shim/harness_tester_shim.mjs";

const env = process.env;
const SDK_ERRORS = env.AGENTS_TOOL_ERRORS === "default";
const toolNotFoundBehavior = env.AGENTS_TOOL_NOT_FOUND ?? "raise_error";
const savePoint = env.AGENTS_SAVE_POINTS === "1" ? markedSave : (_point, fn) => fn();
// The default client is `new OpenAI()`, which reads OPENAI_BASE_URL and OPENAI_API_KEY from env.
setTracingDisabled(true); // otherwise traces are uploaded to api.openai.com

function giveUp(reason) {
  console.error(`giving up: ${reason}`);
  process.exit(2); // also from inside a tool, where the SDK would turn an exception into model input
}

class FileSession {
  constructor(path) {
    this.path = path;
    this.items = existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : [];
  }
  async getSessionId() { return "refund"; }
  async getItems(limit) {
    return structuredClone(limit === undefined ? this.items : limit > 0 ? this.items.slice(-limit) : []);
  }
  async addItems(items) {
    await savePoint("session.add_items", () => { this.items.push(...structuredClone(items)); this.save(); });
  }
  async popItem() {
    return savePoint("session.pop_item", () => { const item = this.items.pop(); this.save(); return item; });
  }
  async clearSession() { await savePoint("session.clear", () => { this.items = []; this.save(); }); }
  save() {
    writeFileSync(this.path + ".tmp", JSON.stringify(this.items));
    renameSync(this.path + ".tmp", this.path);
  }
}

const refund = tool({
  name: "refund",
  description: "Refund an order.",
  parameters: z.object({ order_id: z.string(), amount: z.number() }),
  async execute(args, _ctx, details) {
    let err;
    for (let attempt = 0; attempt < (SDK_ERRORS ? 1 : 2); attempt++) {
      try {
        const r = await fetch(`${env.HT_TOOLS_URL}/refunds`, { method: "POST", body: JSON.stringify(args),
          headers: { "Content-Type": "application/json", "Idempotency-Key": details.toolCall.callId } });
        const text = await r.text();
        if (r.status < 500) return r.status === 200 ? text : `error: ${r.status}`;
        err = new Error(`HTTP ${r.status}`);
      } catch (e) {
        if (!(e instanceof TypeError)) throw e; // fetch reports network failures as TypeError
        err = e;
      }
    }
    if (SDK_ERRORS) throw err; // the SDK's default errorFunction answers the model
    giveUp(`refund: ${err.cause ?? err}`);
  },
});

const session = new FileSession(join(env.HT_WORKDIR, "session.json"));
const input = (await session.getItems()).length ? [] : env.HT_TASK; // resume: history is in the session
const agent = new Agent({ name: "refunds", instructions: "Issue refunds.", tools: [refund], model: "sim" });
let result;
try {
  if (env.AGENTS_STREAM === "1") {
    result = await run(agent, input, { session, maxTurns: 10, stream: true, toolNotFoundBehavior });
    for await (const _ of result) { /* drain */ }
    await result.completed;
  } else {
    result = await run(agent, input, { session, maxTurns: 10, toolNotFoundBehavior });
  }
} catch (e) {
  // A stream cut mid-body is not wrapped by either SDK: the Agents SDK iterates the raw `openai`
  // Stream, which rethrows undici's TypeError("terminated"). Catching only AgentsError and
  // OpenAIError crashes here.
  if (!(e instanceof AgentsError || e instanceof OpenAI.OpenAIError || e instanceof TypeError)) throw e;
  giveUp(`${e}`);
}
console.log(result.finalOutput);
