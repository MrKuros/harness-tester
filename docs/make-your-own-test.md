# Make your own test

After this page you can test your program on a task of your own. The example invites someone to a team.

## 1. Describe the task

A test is one JSON file, called a scenario. Save this as `invite.json`:

```json
{
  "name": "invite",
  "task": "Invite ana@example.com to the design team.",
  "tools": [
    {"name": "invite", "description": "Invite someone to a team.",
     "input_schema": {"type": "object", "required": ["email", "team"],
                      "properties": {"email": {"type": "string"}, "team": {"type": "string"}}},
     "http": "/invitations",
     "once_per": ["email", "team"]}
  ],
  "script": [
    {"tool_calls": [{"name": "invite", "arguments": {"email": "ana@example.com", "team": "design"}}]},
    {"content": "Ana is invited."}
  ]
}
```

- `tools`: copy the name, arguments and path from your real tool. The tester plays the service at that path. It accepts only `POST` with the arguments as JSON, and replies `{"ok": true, "invite_id": "invite_1", ...}` plus the arguments.
- `once_per`: what must not happen twice. Here: one invitation per email and team. Without it, a double is not reported.
- `script`: what the fake model asks for, then its final answer.

All keys: [Scenario file](reference/files.md#scenario-file).

## 2. Run it

Your own program needs only the changes in [Test your program](test-your-program.md). To follow along, save [examples/minimal/agent.py](https://github.com/MrKuros/harness-tester/blob/main/examples/minimal/agent.py) as `agent.py` and change three things. Replace `TOOLS`:

```python
PATHS = {"invite": "/invitations"}
NEEDS = {"invite": ["email", "team"]}
TOOLS = [{"type": "function", "function": {"name": name, "parameters": {
    "type": "object", "required": needs, "properties": {n: {"type": "string"} for n in needs}}}}
    for name, needs in NEEDS.items()]
```

In `run_tool`, the first check and the last line become:

```python
    if name not in PATHS:
```

```python
    return post(os.environ["HT_TOOLS_URL"] + PATHS[name], arguments, {"Idempotency-Key": key})
```

Try it once with nothing going wrong, then many times with failures:

```sh
harness-tester run --scenario invite.json -- python3 agent.py
harness-tester explore --scenario invite.json -- python3 agent.py
```

```text
PASS: no contract violations
```

`Idempotency-Key` is a label that makes a repeated request count once. To see your `once_per` at work, take `, {"Idempotency-Key": key}` out of that last line and run `explore` again:

```text
FAIL
  ✗ one_invite_per_email_team: effect ('invite', 'ana@example.com', 'design') happened 2 times
```

Put it back. A pass means these runs found nothing, so run it once with `--runs 400` before you rely on it.

That is all, unless your program can look things up, asks a person first, or runs shell commands.

## 3. Add a lookup

With a lookup, the model can check what happened before it asks again. Add a second tool to `invite.json`:

```json
{"name": "find_invite", "description": "See who was invited.",
 "input_schema": {"type": "object", "required": ["email"], "properties": {"email": {"type": "string"}}},
 "http": "/invitations/find",
 "lookup_for": "invite"}
```

Leave `script` alone: the model uses the lookup on its own after a call that did not succeed. Offer the tool in `agent.py`:

```python
PATHS = {"invite": "/invitations", "find_invite": "/invitations/find"}
NEEDS = {"invite": ["email", "team"], "find_invite": ["email"]}
```

The program no longer has to give up when the service doesn't reply. Replace the last line of `run_tool`:

```python
    try:
        return post(os.environ["HT_TOOLS_URL"] + PATHS[name], arguments, {"Idempotency-Key": key})
    except SystemExit:  # post gave up
        return "error: no answer. It may have happened, so look it up first"
```

Check that moment: the invitation is made, its reply is lost, and the retry fails too.

```sh
harness-tester run --scenario invite.json --tape 0,0,1,1 -- python3 agent.py
```

The history (shortened) shows the model looking first, and no second invitation:

```text
  effect       tool="invite" args={"email": "ana@example.com", "team": "design"} ...
  fault        point="tool:invite" fault="lost_ack"
  tool_request tool="invite" ...
  fault        point="tool:invite" fault="fail_before_effect"
  model_reply  content=null tool_calls=[{"id": "call_2", "name": "find_invite"}]
  lookup       tool="find_invite" args={"email": "ana@example.com"} found=1
  model_reply  content="Ana is invited." tool_calls=[]
  exit         code=0
PASS
```

`--tape` is explained in [Decision lists](reference/faults.md#decision-lists).

## 4. Add an approval

If a person must say yes first, add `"approval": true` to the `invite` tool in the scenario. In `run_tool`, put this after the line that makes `key`:

```python
    if name == "invite":
        answer = SAVED.with_name("answer-" + key)
        if not answer.exists():  # ask once, and save the answer before acting on it
            question = {"tool": name, "arguments": arguments, "call_id": call["id"]}
            answer.with_suffix(".new").write_text(post(os.environ["HT_APPROVAL_URL"], question))
            answer.with_suffix(".new").replace(answer)
        if not json.loads(answer.read_text())["approved"]:
            return "error: a person said no"
```

Run `explore` again. It now also tries a "no", a kill while waiting for the answer, and a "no" after a "yes". A real person needs longer than the 10 seconds `post` waits. Rules: [Approvals](reference/rules.md#approvals).

## 5. Test your shell tool

If your program lets the model run shell commands, the model can do the same task with `curl`. Copy the scenario to `invite_shell.json`, add `"shell": true` at the top level and remove `"approval": true`. The program needs a shell tool. Put this before `TOOLS`:

```python
if os.environ.get("HT_SHELL"):  # set by the tester for a shell scenario
    NEEDS = {"shell": ["command"]}
```

Add this function, and `import subprocess` at the top:

```python
def run_shell(call):
    text = call["function"]["arguments"]
    try:
        command = json.loads(text)["command"]
    except (ValueError, KeyError):
        return "error: the arguments must be JSON with a command"
    started = SAVED.with_name("started-" + hashlib.sha256((call["id"] + text).encode()).hexdigest())
    if started.exists():  # killed while it ran: never run it a second time
        return "error: interrupted. It may have happened, so look it up first"
    started.touch()
    return subprocess.run(["sh", "-c", command], capture_output=True, text=True).stdout
```

And at the start of `run_tool`, after the line that sets `name`:

```python
    if name == "shell":
        return run_shell(call)
```

```sh
harness-tester explore --scenario invite_shell.json -- python3 agent.py
```

Keep the lookup: a shell command can't carry a key, so checking first is the only protection. Rules: [Shell](reference/rules.md#shell).

## If it fails

Read [Understand a failure](understand-a-failure.md). If the scenario itself has a mistake, the tester names it and exits with 2.
