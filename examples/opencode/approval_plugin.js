// opencode plugin that asks the tester's approval desk (docs/reference/rules.md#approvals) before a refund.
// opencode has no hook commands like Claude Code's. A plugin's "execute.before" hook runs before each
// tool call, and an error thrown there blocks the call and goes to the model.
// It asks every time and saves nothing, for the reasons given in ../approval_hook.py.
import { writeFileSync } from "node:fs";
import { join } from "node:path";

export default {
  id: "approval",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", async ({ tool, id, input }) => {
      if (!tool.endsWith("__refund")) return; // only refunds need a "yes"; a lookup does not
      const res = await fetch(process.env.HT_APPROVAL_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tool, arguments: input, call_id: id }),
      });
      const { approved } = await res.json();
      if (approved !== true) throw new Error("The user denied this refund.");
    });
    // opencode carries on without a plugin that fails to load. This file tells harness.py it did load.
    writeFileSync(join(process.env.HT_WORKDIR, "approval-plugin-loaded"), "");
  },
};
