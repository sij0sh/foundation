# CI read-back rules

After the harness pushes a commit, read that commit's Actions result back with `scripts/ci_read.py`.
It is read-only and prints one bounded JSON envelope; raw `gh run view --log` is never fetched, so
no runner chatter, ANSI or timestamps reach an agent's context. One envelope names the failing step
and the route that owns the fix.

```sh
python scripts/ci_read.py --root .                 # HEAD's run, wait up to 300s
python scripts/ci_read.py --root . --commit <sha> --workflow guardrails --no-wait
python scripts/ci_read.py --root . --commit <sha> --artifact ci-guard-report --max-text 2000
```

The envelope is `{schema, available, reason, repo, commit, workflow, run, jobs, annotations, artifact,
correction, gaps}`: `run` and each job's `failed_steps` carry the conclusions, `annotations` holds
the flattened check-run lines `{level, path, line, title, message}`, one optional artifact file is
extracted, and `correction` says `{route, capability, reasons, next_actions}`.

## When it runs

- After a push, and against the sha that was pushed (`--commit`), never against the working tree and
  never as a pre-push check.
- Only the harness pushes; this script never commits, pushes, retries a workflow, edits a workflow
  file, or opens a PR. Read, classify, report.
- Exit 2 is not a pass. `available: false` with `reason: no-token`, `no-run` or `incomplete` means
  the result was not observed: report that, and never write "CI is green".

## The loop

1. Read: run `ci_read.py` once per round and keep only the envelope.
2. Classify: `correction.route` and `correction.capability` say who acts next; `reasons` names the
   exact job, step or annotation that matched; `next_actions` are argv-level commands.
3. Repair: one bounded round per route, on the same branch, as one commit.
4. Re-read that new sha. At `attempt_cap` - one round per route and two rounds per commit - stop and
   report the envelope, the commits tried and the remaining `gaps` to the user.

| route | who acts | what one round may do |
| --- | --- | --- |
| `reject_to_worker` | a worker, scoped to `capability` | fix the code or test that failed; one commit |
| `prune_or_migrate` | the user | nothing automatically: flag TTL and ownership are a product decision |
| `escalate_tampering` | the user | nothing: protected-suite or runner-config edits are never self-approved |
| `review_mutants` | the user, then a worker | nothing until the user picks which surviving mutants matter |
| `escalate_environment` | foundation, not a worker | fix credentials, token scope or install steps; the code is innocent |
| `review_required` | the user | nothing until the failure is routed; `gaps` says what was unrouted |
| `none` | nobody | the run for that commit completed green |

## What is never auto-repaired

- Protected-suite or runner-config edits, and any `escalate_tampering` route: the same change that
  repairs the red run could disarm the check that found it.
- Feature-flag TTL and owner changes (`prune_or_migrate`): prune or migrate is the user's call, and a
  worker that deletes flags to turn CI green has hidden a finding.
- Mutation survivors (`review_mutants`): a mutant is a question about intent, not a compile error.
- Environment, auth, token, secret, install and checkout failures (`escalate_environment`): the fix is
  a credential or a scope, and no amount of code editing makes a 401 pass.
- Anything unrouted (`review_required`): report it, keep the envelope, ask.

## Token setup

```sh
export ACTION_TOKEN=...    # fine-grained PAT: Actions read-only, Metadata read-only
```

- Fine-grained PAT on the target repository with `Actions: read-only` and `Metadata: read-only`, and
  nothing else: no Contents, no Workflows, no Checks write. Reads only, so a leaked token cannot
  change a run.
- The script reads the process environment only: first non-empty of `ACTION_TOKEN`, then
  `GITHUB_TOKEN`, then `GH_TOKEN`. It must be in the environment of the process that runs the
  read-back, set either way:
  - a bare `ACTION_TOKEN=...` line, mode 600, in your platform's login-environment mechanism (for
    systemd, an `environment.d` drop-in, whose generator ignores any line starting with `export`) -
    applied at login, so log in again and restart the harness;
  - a plain `export ACTION_TOKEN=...` in the shell that starts the harness.
- The script does not read a `.env` file: one is honoured only when something injects it, e.g.
  `[env] _.file = ".env"` in `mise.toml` for `mise run ci-read` - `mise` does not load `.env` on its
  own, and that setting reaches only the processes it launches. Keep the value out of tracked
  files: not `mise.toml`, a workflow file, a README, a commit or a test fixture.
- The token is never printed, logged or stored, and every error body is scrubbed before printing. If
  it ever appears in a log or an issue, rotate it.
- No token means no request at all: the script exits 2 with `reason: no-token` before any HTTP call.

## Exit codes

| exit | `available` | meaning |
| --- | --- | --- |
| 0 | true | a run for that exact commit completed with `conclusion: success` |
| 1 | true | a run completed with another conclusion: `failure`, `cancelled`, `timed_out`, `action_required`, `stale`, `startup_failure`, `unknown` (completed with no conclusion) |
| 2 | false | undeterminable: `no-token`, `no-repo`, `no-commit`, `unauthorized`, `forbidden`, `not-found`, `unprocessable`, `rate-limit`, `network`, `http-NNN`, `no-run`, `incomplete` |

Only exit 0 is a pass, and only after a run for that exact commit was observed green. With
`available: false` the correction stays at the default `review_required` with no reasons or actions:
nothing was read, so there is nothing yet to route.

## Pairing with `ci-guard gate`

- Before the push: `ci-guard gate --base origin/main --head HEAD` is the cheap local check. It reads
  the diff, so it catches protected-file edits, skip/focus, assertion drops, import boundaries and
  test-quality rules in seconds, without a runner.
- After the push: `ci_read.py` is the clean-room backstop. Only Actions sees the full job matrix -
  installs, token scope, runner config, flag TTL, the mutation gate - and only the read-back proves
  the pushed sha actually went green.
- The route vocabulary is shared (`reject_to_worker`, `prune_or_migrate`, `escalate_tampering`,
  `review_mutants`), so one decoder handles a local gate result and a read-back envelope;
  `escalate_environment`, `review_required` and `none` exist only in the read-back.
