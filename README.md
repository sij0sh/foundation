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
| `validate` | Run the approved checks and report what changed and what remains. |

`interview` and `assess` talk to the user; run them in the main agent context. `scripts/audit.py` and `scripts/validate.py` are read-only and never execute project code.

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
references/              greenfield and brownfield rules
assets/                  mise, CI, Renovate, and ADR templates
docs/architecture.md     architecture overview
docs/adr/                accepted decisions
tests/                   unit and integration tests
```

## Status

Version 0.0.1 (`VERSION`). Local-only for now: no remote, CI, or dependency-update service is configured. `assets/ci.yml` and `assets/renovate.json` are ready to adopt once a remote exists. Project decisions are recorded in `.agents/foundation.json`. Drift checking, external adapters and profiles are deferred with their reopen conditions in `docs/adr/0003-capability-registry-and-derived-levels.md`.
