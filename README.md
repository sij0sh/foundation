# foundation

Audit, plan, and bootstrap a repository's project foundation: pinned toolchains, one-command setup, tests and lint, CI, dependency updates, migrations, infrastructure as code, ADRs, architecture docs, secrets hygiene, and onboarding.

This repository is the skill itself. An agent reads `SKILL.md`; `scripts/workflow.py` owns the stage order.

## Quick start

Requires Python 3.9+ (`python3` on Linux/macOS, `python` on Windows). Development tools are pinned with [mise](https://mise.jdx.dev/).

```sh
mise install
mise run check
python3 scripts/workflow.py start
```

Run each printed stage as its own execution, then pipe the JSON payload into `done --stage <stage>` until the workflow prints `DONE`.

| Stage | Purpose |
| --- | --- |
| `discover` | Read-only audit and project classification. |
| `interview` | Ask only the decisions the repo and record cannot answer. |
| `assess` | Confirm or lower each capability's derived level, then propose fixes and ask what to apply. |
| `apply` | Implement only the approved items and write the decisions record. |
| `guard` | Ask the guardrail gate about the committed range; a repairable failure gets one bounded round back in `apply`. |
| `validate` | Run the approved checks and report what changed and what remains. |

`interview` and `assess` talk to the user; run them in the main agent context. `scripts/audit.py` and `scripts/validate.py` are read-only and never execute project code.

## Reading CI back

After a push, `scripts/ci_read.py` reads that commit's Actions result back as one bounded JSON envelope and classifies a red run into a correction route. It prints no run logs and never pushes, retries or edits. It needs a fine-grained token scoped to `Actions: read-only` plus `Metadata: read-only`, exported as `ACTION_TOKEN` (else `GITHUB_TOKEN`, then `GH_TOKEN`); with no token it exits 2 and reports `no-token` without calling the API.

```sh
mise run ci-read
python3 scripts/ci_read.py --root . --commit "$(git rev-parse HEAD)" --workflow guardrails
```

Exit 0 means the run for that exact commit was observed green, 1 means it completed red, and 2 means the result is undeterminable. See `references/ci-readback.md`.

## Development

```sh
mise run test      # stdlib unittest suite
mise run lint      # ruff
mise run check     # lint + test
mise run audit     # read-only project audit
mise run validate  # read-only changed-file checks
```

The scripts must stay Python 3.9+ and standard-library-only; ruff is a development-only tool. `tests/test_imports.py` enforces the import rules.

## Layout

```text
SKILL.md                 agent-facing entrypoint and rules
VERSION                  skill version
scripts/workflow.py      CLI: start, status, abandon, done
scripts/workflowlib/     stages, CLI helpers, optional state storage
scripts/workflowlib/registry.py  capability outcomes, evidence globs, and enforcing task names
scripts/audit.py         read-only project scan (JSON)
scripts/validate.py      read-only changed-file checks (JSON)
scripts/ci_read.py       read-only GitHub Actions read-back (JSON)
references/              greenfield, brownfield, credential and CI read-back rules
assets/                  mise, CI, Renovate, ADR, guardrail-gate and credential-inventory templates
docs/architecture.md     architecture overview
docs/adr/                accepted decisions
tests/                   unit and integration tests
```

## Status

Version 0.2.0 (`VERSION`): the stage graph is `discover -> interview -> assess -> apply -> guard -> validate`, and the guardrail gate ships as an adapter. The gate itself is external: the skill probes it, renders its inputs and routes its verdict, and blocks instead of passing when it is absent. Credentials have a review process and a committed inventory, `.agents/credentials.yaml`, that holds names and metadata only and is checked by `scripts/validate.py`. `assets/ci.yml`, `assets/guard/ci-guardrails.yml` and `assets/renovate.json` are templates this repo has not adopted. Project decisions are recorded in `.agents/foundation.json`. Drift checking, profiles and the remaining adapters are deferred with their reopen conditions in `docs/adr/0003-capability-registry-and-derived-levels.md` and `docs/adr/0004-guardrail-gate.md`.
