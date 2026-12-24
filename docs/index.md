# harness-tester

Crash-test the program around your AI model, with a fake model and fake services. No API keys.

```sh
harness-tester explore -- python3 my_program.py
```

This runs your program again and again, makes something go wrong each time, and checks what really happened. A bug looks like this (shortened):

```text
FAIL
  ✗ one_refund_per_order_id: effect ('refund', '42') happened 2 times
minimal tape: [0, 0, 2] (from [0, 0, 2])
repro written to repro.json; rerun with: harness-tester replay repro.json
```

The code and the options call your program a *harness*.

| I want to | Page |
| --- | --- |
| install it and see a failure | [Get started](get-started.md) |
| test my own program | [Test your program](test-your-program.md) |
| know what went wrong and fix it | [Understand a failure](understand-a-failure.md) |
| test another task than refunds | [Make your own test](make-your-own-test.md) |
| test several programs, or every pull request | [Many programs and CI](many-programs-and-ci.md) |
| let a coding agent do it | [Coding agents](coding-agents.md) |
| solve a problem with the tester | [Troubleshooting](troubleshooting.md) |
| look up an option, a rule or a check | [Commands](reference/commands.md), [Rules](reference/rules.md), [Checks](reference/checks.md) |
| see how popular coding agents do | [Showdown](https://mrkuros.github.io/harness-tester/) |
