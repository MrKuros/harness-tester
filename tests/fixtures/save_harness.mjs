// Fixture: save points from the JS helper. argv[2] picks the case; always exits 2.
import { savePoint } from "../../src/harness_tester/shim/harness_tester_shim.mjs";

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const tag = (name) => async () => { await tick(); console.error(name); };
const kase = process.argv[2];
if (kase === "concurrent") { // two saves at once: the tester orders them
  await Promise.all([savePoint("a", tag("a")), savePoint("b", tag("b"))]);
} else if (kase === "nested") { // a save inside a save is one save, not a deadlock
  const v = await savePoint("outer", () => savePoint("inner", () => 42));
  if (v !== 42) throw new Error(`got ${v}`);
} else if (kase === "later") { // scheduled from inside a save, run after it: a save of its own
  await new Promise((resolve) => savePoint("a", () => {
    setTimeout(() => savePoint("b", () => {}).then(resolve), 20);
  }));
} else if (kase === "throws") { // end is still sent, the error still surfaces
  await savePoint("x", () => { throw new Error("boom"); }).catch((e) => console.error(e.message));
}
process.exit(2);
