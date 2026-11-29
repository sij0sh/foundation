# Guardrail gate rules

The `guard` stage asks one external gate whether the commits a change added may pass. An unavailable
gate blocks the run: a change is never green because the gate could not be asked.

The stage ships in foundation 0.1.0 and is not in `ORDER` yet, so `scripts/workflow.py` still prints
`APPLY` then `VALIDATE`. Until it ships, `scripts/workflowlib/guard.py` only probes and builds argv.

## When it runs

- Between `apply` and `validate`, over `base..head` - commits only, never the working tree.
- `base` is the commit observed at `discover` and never moves; a repair only adds commits. It reaches the record only when `apply` writes it, so discovery stays read-only.
- `guard` never edits, stages, commits or pushes. `apply` is the only committer: `git add --` and
  `git commit -m`, never `--amend`, `-a`, `--no-verify` or a push.

## The contract

`scripts/workflowlib/guard.py` builds the argv; the stage runs it and reads one JSON result. No skill
file names a host, a repository or a version, and the skill never installs the gate.

```sh
<your-gate> gate --base <sha> --head <sha>
<your-gate> check-flags flags.json     # only when flags.json exists
```

| result key | meaning |
| --- | --- |
| `status` | the gate's verdict word |
| `exit_code` | `0`, `2` or `3`, repeated in the body so the file is self-contained |
| `base_ref` | the base actually diffed; a different base than requested is a fault |
| `stages` | per-stage outcomes, so a skipped stage stays visible |
| `violations` | `{stage, rule_id, severity, file, line, message, route}` |
| `mutation_summary` | the mutation stage's counts, or the reason it skipped |

| exit | meaning | what the harness does |
| --- | --- | --- |
| `0` | accept | advance to `validate` |
| `2` | tool fault: bad arguments, unreadable input, a crashing stage | one retry with the identical argv, then blocked |
| `3` | violations | route each violation, see below |

Exit `2` is neither a pass nor a code failure: one retry with the same argv separates a transient fault
from a broken invocation, and a second `2` blocks the run with the fault reported.

## Routes

| route | who acts | what one round may do |
| --- | --- | --- |
| `reject_to_worker` | a worker, scoped to the reported files | one bounded repair round back to `apply`, then re-run the gate |
| `prune_or_migrate` | the user | nothing automatically: flag TTL and ownership are a product decision |
| `review_mutants` | the user | nothing until the surviving mutants are judged; the report goes with the escalation |
| `escalate_tampering` | the user | nothing: stop the run at once, at any round |

Repair rounds are capped by `attempt_cap`; at the cap the run ends with the violations and rounds tried.
`escalate_tampering` stops at once, since a repair must not disarm the check that found the failure.

## Preconditions

The stage check computes these itself and never trusts the payload:

| condition | reason | result |
| --- | --- | --- |
| `git status --porcelain` is not empty | `dirty-tree` | blocked |
| `HEAD` equals `base`, so nothing was committed | `no-commit` | blocked |

Neither is a skip: a dirty tree lets the commit-diffing stages pass vacuously while the worktree stage
sees the edit, and an empty range has nothing to compare. A claimed `pass` exits 1.

## Inputs and the artifact

Two files are rendered from the approved plan, both plain text because the skill ships no YAML library:
`.harness/invariants.yaml` (one advisory row per invariant a plan item names; a row already in the file is
kept exactly as written) and the task manifest the gate reads (`type: feature` and
`allow_test_edit: false` unless every file of the item is a test path, so a repair cannot edit the suite
that caught it). Nothing renders `required`.

The verdict is written once per round to `.agents/artifacts/guard/gate.json`, together with the `decision`
it routes to (`accept`, `repair`, `escalate`, `blocked`). The decision is recomputed from the verdict every
round and is never read back as evidence: a later round that skips the gate cannot inherit an earlier
accept. `validate` needs an `accept` for `outcome: complete`; an absent artifact is not evidenced, and a
`failed` outcome needs none. Keep `.agents/artifacts/` ignored in the repo's `.gitignore`, or the
artifact dirties the tree and the next round blocks on `dirty-tree`.

## Degradation

| state | `available` | `version` | `match` | run |
| --- | --- | --- | --- | --- |
| binary not on `PATH` | false | null | null | blocked: unavailable, never pass |
| `gate --help` exits nonzero, or the probe times out | false | null | null | blocked: unavailable |
| binary runs, distribution version unreadable | true | null | null | proceeds; null is not a mismatch |
| binary runs, version readable | true | value | checked against the pin | proceeds; `match` is reported |

A pin of `null` means the repo declared none, so the gate runs unpinned and the result says so. `strict`
is reserved for repos that want a mismatch to block; nothing acts on it yet.

## The pin

The pin is repo data, never code: a repo writes `guard: {pin, source, strict}` into its own
`.agents/foundation.json`, and `guard.config` reads it tolerantly. `source` only says where that repo
installs from; the skill never reads, echoes or acts on it. Nothing under `scripts/`, `references/` or
`assets/` restates a version, so a borrowed skill cannot pin one tool for every repository.

## Installing a gate

Setup is the operator's, because the skill probes and never installs:

| route | when |
| --- | --- |
| `PATH` | the image or the operator already provides `<your-gate>`; nothing to do |
| `pipx install <your-gate>` | a package published on an index |
| `uvx --from <your-gate> <your-gate> gate --help` | one-off run with no persistent install |
| `python -m pip install <your-wheel>.whl` | an audited wheel, or an offline machine that ships one |

A private index needs a token in the environment of that one install command (`<your-token>`), and the
skill never reads, stores or prints it; a public install needs none. Offline with no wheel means absent:
`available: false`, blocked, never green. `<your-pin>` is whatever the repo's record says, and this page
restates no version on purpose.

## Swapping the implementation

The contract is the interface: an argv shape (`gate --base --head`, `check-flags <path>`), the JSON
result above and exit `0`/`2`/`3`. `ci-guard` is the reference implementation; another binary that
honours the same shape is a drop-in, chosen by `TOOL` or the `path` argument. The route vocabulary is
shared with `references/ci-readback.md`, so one decoder reads a local result and a read-back.
