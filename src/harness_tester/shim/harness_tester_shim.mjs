// Save points for JavaScript harnesses under harness-tester (https://mrkuros.github.io/harness-tester/docs/reference/rules/#save-points).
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
// The save this async context is inside, cleared when it ends: work scheduled from inside a save
// (a timer, an unawaited promise) inherits the context, and must not count as nested afterwards.
const inside = new AsyncLocalStorage();

async function post(point, phase) {
  // No timeout of our own: begin waits while another save runs, and a crash is a kill, not an
  // answer. (Node's fetch still gives up after 300 s without response headers.)
  const r = await fetch(URL, { method: "POST", headers: { "Content-Type": "application/json" },
                               body: JSON.stringify({ point, phase }) });
  await r.text();
  if (!r.ok) throw new Error(`harness-tester save point ${phase}: HTTP ${r.status}`);
}

// Run `fn` (sync or async) as one save. `point` names the kind of save; keep ids, counters and
// timestamps out of it, since it decides the canonical order of concurrent saves.
export async function savePoint(point, fn) {
  if (!URL || inside.getStore()?.active) return fn();
  await post(point, "begin");
  const save = { active: true };
  try {
    return await inside.run(save, fn);
  } finally { // also on error: the tester holds every other request until `end`
    save.active = false;
    await post(point, "end");
  }
}
