// Save points for JavaScript harnesses under harness-tester (see PROTOCOL.md "Save points").
// No dependencies (Node 18+ fetch). Copy this file into your harness, or import it by path.
// Outside the tester ($HT_SAVE_URL unset) savePoint just runs the function.
//
//   import { savePoint } from "./harness_tester_shim.mjs";
//   await savePoint("session.add_items", () => writeItems(items));
//
// The tester may kill the process at `begin` (the save never happens) or at `end` (it happened,
// nothing after it did), and orders concurrent saves, so a race between saves becomes a decision.
import { AsyncLocalStorage } from "node:async_hooks";

const URL = process.env.HT_SAVE_URL;
const inside = new AsyncLocalStorage(); // nested saves are one save

async function post(point, phase) {
  // No timeout: begin waits while another save runs, and a crash is a kill, not an answer.
  const r = await fetch(URL, { method: "POST", headers: { "Content-Type": "application/json" },
                               body: JSON.stringify({ point, phase }) });
  await r.text();
  if (!r.ok) throw new Error(`harness-tester save point ${phase}: HTTP ${r.status}`);
}

// Run `fn` (sync or async) as one save. `point` names the kind of save; keep ids, counters and
// timestamps out of it, since it decides the canonical order of concurrent saves.
export async function savePoint(point, fn) {
  if (!URL || inside.getStore()) return fn();
  await post(point, "begin");
  try {
    return await inside.run(true, fn);
  } finally { // also on error: the tester holds every other request until `end`
    await post(point, "end");
  }
}
