# Why it exists

The main choices, and what the tester cannot test.

An AI agent is a model plus the program around it. That program runs tools, saves progress, retries and recovers after a crash. When it gets this wrong, a customer can be paid twice, often with no error shown. In [one study of 255 bug reports](https://arxiv.org/abs/2607.15684), 42% of the bugs were silent. [Other tools](history.md#other-tools-and-studies) covered only parts of this when the project started.

## The main choices

**A separate program, reached over HTTP.** Your program runs as it is, in any language. The price: the tester sees only requests, not what happens between them.

**A fake model.** It is free, needs no keys, and gives the same answers every time. The tester checks your program, not the model.

**The fake world decides.** A check counts the refunds that were really paid. "Refund issued" in the output proves nothing.

**Real kills.** The program is really stopped and must continue from its real files. A pretend crash inside the program could behave differently.

**A list of numbers instead of pure chance.** A failure that shows up once in 100 runs is hard to fix. With a list it can be [run again and made shorter](how-it-works.md#decision-lists).

**Each problem once, then random mixes.** First the tester tries each problem that a normal run can meet, alone. So none of these is missed by bad luck.

**Save points instead of looking inside.** Your program can tell the tester "I am about to save" and "I have saved". That takes two small requests in any language. The first plan was to control Python programs from the inside. [Why that was dropped](history.md#why-m3-changed-2026-12-02).

**Tests are JSON files.** You can write one without knowing Python, and a saved failure carries its whole test with it.

## What it cannot test

**How good the model or its answers are.** The fake model never reads your prompt.

**Better wording for the model.** The fake model asks again until it sees a success. If your fix only changes an error text so that a real model stops, the result here stays the same.

**Faster time.** There is no fake clock. Waits and timeouts take real time, and a process that runs longer than 30 seconds counts as stuck.

**A service that stays down.** A run has only a few problems, so services always come back.

**A crash at any line of code.** Kills come while a request is open or around a save point. A gap between two saves that are not marked can be missed.

**The order of work inside your program.** Only the order of requests and marked saves is controlled, not threads or background tasks.

**Two copies working on the same task.** The tester starts a new copy only after the old one is gone.

**Power loss.** A kill stops your program, not the computer. Data that the system has not yet written to disk survives here, but would be lost in a power cut.

**Repeats that the service ignores.** If your program sends a request twice with the same key, the service does the work once. That passes, because it is the recommended way to retry.

**Programs that escape a kill on macOS.** If your program starts a server in a session of its own, only Linux lets the tester find and kill it.

**Everything.** A pass means that these runs found nothing. More `--runs` look further.
