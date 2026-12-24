---
name: Framework finding
about: The tester found a bug in an agent framework or SDK
labels: finding
---

**Framework and version**

For example: `langgraph==1.0.3`, `@openai/agents@0.23.1`.

**Harness command**

The command after `--`, plus any env vars it needs (a repro records the
command, not your environment).

```sh
uv run harness-tester explore -- ...
```

**Repro JSON**

Paste the repro file the tester wrote, or attach it. Check that
`uv run harness-tester replay repro.json` gives the same failure.

Check the repro for keys and private paths first: it holds the command, tool
arguments and the end of stderr.

```json

```

**What happened**

Which check failed, and what the history shows (for example: the refund was
paid twice after a kill and restart).

**What you expected**


**Upstream issue**

Link it here if you already reported it to the framework.
