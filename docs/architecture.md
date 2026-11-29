# Architecture

`foundation` is a stateless, agent-driven workflow. A script owns the stage order; the agent performs one stage per execution and carries the results forward.

```mermaid
flowchart LR
  U[User request] --> S[start]
  S --> D[discover]
  D --> I[interview]
  I --> A[assess]
  A -->|approved items| P[apply]
  A -->|nothing approved| Z[DONE]
  P --> G[guard]
  G -->|accepted range| V[validate]
  G -->|reject_to_worker| P
  G -->|tampering, escalation, at cap| Z
  V --> Z
  D -. read-only .-> AUD[audit.py]
  V -. read-only .-> VAL[validate.py]
  A -. rules .-> REF[references/]
  P -. templates .-> ASS[assets/]
```

## Components

- `scripts/workflow.py` is the CLI. `start` prints the first stage; `done --stage S` validates the finished stage's JSON payload and prints the next. `guard` runs between `apply` and `validate` and may hand one bounded repair round back to `apply`, so `validate` always ends the run.
- `scripts/workflowlib/steps.py` is the single source of stage order, prompts, and payload checks. `scripts/workflowlib/registry.py` is the single source of capabilities: each id's outcome, its file evidence, and the task names that would enforce it, on the ordered level axis. `MODE = 'stateless'` means nothing is saved between executions.
- `scripts/workflowlib/flow.py` implements start/status/done/abandon for both modes; `cli.py` handles JSON input and printed commands; `storage.py` provides the optional stateful backend.
- `scripts/audit.py` derives each capability's level from file and task evidence and reports git facts, without executing project code. `scripts/validate.py` parses only changed or untracked files and checks for committed secrets, and judges the credential inventory whole-tree because an inventory is either complete or it is not. `scripts/ci_read.py` is read-only too, but sits outside the stage graph: it reads one pushed commit's Actions result back as a bounded envelope and leaves `ORDER` unchanged.
- `references/` supplies greenfield, brownfield, credential and CI read-back rules; `assets/` supplies templates that `apply` adapts to the target repo.

## Invariants

- **Stateless:** the orchestrator carries the user's request and earlier stage results. No run state is written.
- **Read-only tools:** `audit.py` and `validate.py` never run project code.
- **Consent before writes:** no project file is written until the user approves specific items in `assess`.
- **Derived levels:** a capability's level comes from file and task evidence; the agent may mark an approved id `n/a` but never claims a level above the derived floor.
- **Delegated enforcement:** the skill requires the target project to enforce its own boundaries; `audit.py` only recognises the declared tool and its wiring.
- **Portable runtime:** scripts remain Python 3.9+ and standard-library-only; optional parsers degrade to `skipped`.
- **One capability per change:** `apply` writes only approved items and keeps existing project conventions.
- **Decisions:** accepted and declined items are recorded in `.agents/foundation.json` for the next run.

## Data flow

The user request enters at `start`. `discover` passes audit JSON and a classification to `interview`, which records decisions; `assess` turns the derived levels and evidence into a report and an approval list. If the list is empty the run ends. Otherwise `apply` writes the approved files and the decisions record under the autonomy bounds agreed at assess. `guard` then asks the external gate about that committed range on a clean tree: a `reject_to_worker` violation is one repair round back in `apply` while `round` is below `attempt_cap`, an `escalate_tampering` route or the cap ends the run, and an accepted range reaches `validate`, which runs the approved checks and reports the remaining gaps.
