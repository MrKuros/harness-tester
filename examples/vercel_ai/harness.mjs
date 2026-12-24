// Refund agent on the Vercel AI SDK (`ai` 7): a black-box target for harness_tester.
// Node 22+, run `npm install` here first.
//   VERCEL_API=responses (default) | chat   provider model: openai.responses("sim") or openai.chat("sim")
//   VERCEL_STREAM=1                         agent.stream() (streamText) instead of agent.generate() (generateText)
//   VERCEL_PERSIST=1                        save the messages after every step and resume from them
//   VERCEL_SAVE_POINTS=1                    with VERCEL_PERSIST: each save is a save point (docs/reference/rules.md)
// The loop is the SDK's: a ToolLoopAgent (generateText/streamText with stopWhen) runs model call ->
// tool execute -> model call. Model calls keep the SDK default maxRetries=2.
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createOpenAI } from "@ai-sdk/openai";
import { AISDKError, isStepCount, tool, ToolLoopAgent } from "ai";
import { z } from "zod";
import { savePoint as markedSave } from "../../src/harness_tester/shim/harness_tester_shim.mjs";

const env = process.env;
const STATE = join(env.HT_WORKDIR, "messages.json");
const PERSIST = env.VERCEL_PERSIST === "1";
const savePoint = env.VERCEL_SAVE_POINTS === "1" ? markedSave : (_point, fn) => fn();
const openai = createOpenAI({ baseURL: env.OPENAI_BASE_URL, apiKey: env.OPENAI_API_KEY });

function giveUp(reason) {
  console.error(`giving up: ${reason}`);
  process.exit(2);
}

// POST /refunds with 2 attempts and the same key; retry transport errors and 5xx.
// Throwing hands the SDK a tool-error, which it sends back to the model as the tool result.
async function refund(args, { toolCallId }) {
  let err;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(`${env.HT_TOOLS_URL}/refunds`, { method: "POST", body: JSON.stringify(args),
        headers: { "Content-Type": "application/json", "Idempotency-Key": toolCallId } });
      if (r.status < 500) return r.status === 200 ? r.json() : `error: ${r.status}`;
      err = `HTTP ${r.status}`;
    } catch (e) {
      if (!(e instanceof TypeError)) throw e; // fetch reports network failures as TypeError
      err = String(e.cause ?? e);
    }
  }
  throw new Error(`refund failed: ${err}`);
}

// Same idea as the docs' chat store (`saveChat`): the whole ModelMessage list, written then renamed.
function save(messages) {
  writeFileSync(STATE + ".tmp", JSON.stringify(messages));
  renameSync(STATE + ".tmp", STATE);
}

const agent = new ToolLoopAgent({
  model: env.VERCEL_API === "chat" ? openai.chat("sim") : openai.responses("sim"),
  tools: {
    refund: tool({
      description: "Refund an order.",
      inputSchema: z.object({ order_id: z.string(), amount: z.number() }),
      execute: refund,
    }),
  },
  stopWhen: isStepCount(10),
});

const messages = PERSIST && existsSync(STATE) ? JSON.parse(readFileSync(STATE, "utf8"))
                                              : [{ role: "user", content: env.HT_TASK }];
const last = messages.at(-1);
if (last.role === "assistant" && !last.content.some?.((p) => p.type === "tool-call")) {
  console.log("already done"); // a finished run was restarted
  process.exit(0);
}
// Each step's response.messages is its assistant message plus, if tools ran, one tool message.
// They are only available once the step's tools have finished.
// The SDK catches and drops errors thrown by onStepEnd, so a failed save would go unnoticed.
const onStepEnd = PERSIST ? async (step) => {
  messages.push(...step.response.messages);
  try {
    await savePoint("messages", () => save(messages));
  } catch (e) {
    giveUp(`saving messages: ${e}`);
  }
} : undefined;

try {
  let text, finishReason;
  if (env.VERCEL_STREAM === "1") {
    const result = await agent.stream({ messages, onStepEnd });
    for await (const part of result.fullStream) if (part.type === "error") throw part.error;
    [text, finishReason] = [await result.text, await result.finishReason];
  } else {
    ({ text, finishReason } = await agent.generate({ messages, onStepEnd }));
  }
  if (finishReason !== "stop") giveUp(`finish reason ${finishReason}`);
  console.log(text);
  process.exit(0);
} catch (e) {
  if (!AISDKError.isInstance(e)) throw e;
  giveUp(`${e.name}: ${e.message}`);
}
