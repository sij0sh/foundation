---
name: foundation
description: Audit, plan, and bootstrap a repository's project foundation (toolchain versions, local services, CI, dependency updates, migrations, IaC, ADRs, architecture docs, secrets, onboarding) for greenfield or brownfield projects.
disable-model-invocation: true
---

From the project root, drive the run with `scripts/workflow.py` (`python3` on Linux/macOS, `python` on Windows):

1. `start`; run each printed stage as its own execution (fresh subagent when available), passing on the results it needs.
2. Run the printed `done --stage S`, piping JSON when asked; repeat until `DONE`.

`interview` and `assess` talk to the user; run them in the main context.

Every command runs from the project root; `--root` points the run at another tree, and each stage check rejects a report whose root is not the run's. `scripts/audit.py` prints each capability's outcome, evidence and the level it currently reaches; `scripts/validate.py` checks changed files. Both only read and never execute project code.

## What makes a run complete

A run is complete when this question has no consequential unanswered part:

> What failure could still occur in developing, deploying, operating or evolving this project, that its foundation does not address?

Each stage is that question narrowed, and its prompt carries its own form.

## Rules for every stage

- Evidence, not presence. The audit derives at most `configured` from a file or task and `enforced` from named wiring. You may set `n/a`, and only for items the user also approves; otherwise never a level above what the audit derives. A placeholder command or a check nobody runs establishes nothing.
- Outcomes over tools. Recommend a tool only to close a gap, prefer what the project already uses, and give the smallest change that closes it.
- The user decides. No file is written before the user approves specific items in `assess`; a declined item stays declined until the user reopens it.
- Stay inside the sandbox. Never run repository scripts, tasks, hooks or installers you have not read; never provision paid infrastructure, deploy, touch production, rotate secrets or destroy resources. Release and deploy tasks are reported, never run.
- Read a pushed commit's CI back with `scripts/ci_read.py` before believing a change landed. A red run gets one bounded repair round, and its `correction.route` decides repair versus escalate.
- A credential is named, owned, scoped and dated in `.agents/credentials.yaml` before it is used, and its value never leaves the environment it was set in. Read with it; never rotate, provision or store one.
