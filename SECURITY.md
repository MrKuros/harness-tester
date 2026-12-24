# Security

## Report a vulnerability

Please do not open a public issue. Report it privately through GitHub:
on the [repository](https://github.com/MrKuros/harness-tester), go to
**Security**, then **Report a vulnerability**. This opens a private security
advisory that only the maintainers can see.

Say what you found, how to reproduce it, and which version or commit you used.

## What the tester does not do

The tester runs the harness under test as a normal process, with your user's
permissions. It does not sandbox it. A harness can read and write your files,
use the network, and start other programs, just like any program you run
yourself. Only test harnesses you trust, or run the tester inside a container
or VM.

A repro file and a matrix config contain commands that will run. Read them
before you use one from someone else.

The fake model and fake services listen on `127.0.0.1` only.
