# Coding agents

After this page, your coding agent can test your program for you.

## 1. Add the skill

A skill is a file of instructions that a coding agent reads when it needs them. In your project's folder, run:

```sh
harness-tester skill
```

```text
written to .claude/skills/harness-tester/SKILL.md
written to .agents/skills/harness-tester/SKILL.md
```

Both files are the same. Together they cover:

| Coding agent | Reads | Call the skill with |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `.claude/skills` | `/harness-tester` |
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `.agents/skills` | `$harness-tester` |
| [opencode](https://opencode.ai/docs/skills/) | both | `@harness-tester` |
| [Goose](https://goose-docs.ai/docs/guides/context-engineering/using-skills) | both | `/skills harness-tester` |

For one folder only, or another agent, name its skills folder:

```sh
harness-tester skill --dir .goose/skills
```

## 2. Ask

Call the skill, then say what you want:

> Test my refund agent. It starts with `python3 agent.py`.

The agent finds where your program starts, connects it to the tester, runs the tests, and explains what failed. The skill tells it to ask you before it changes production code, and never to use real keys or services. These are instructions, not a lock: keep real keys out of the terminal it works in.

## 3. Update it

Run `harness-tester skill` again after you update the tester. If a file is different, because it is old or you edited it, it is kept and the command exits with `2`:

```text
harness-tester: .agents/skills/harness-tester/SKILL.md exists and is different
Nothing was written. Pass --force to replace it.
```

`harness-tester skill --force` replaces it. Your edits are lost.

[Read the skill](https://github.com/MrKuros/harness-tester/blob/main/src/harness_tester/skill/SKILL.md)
