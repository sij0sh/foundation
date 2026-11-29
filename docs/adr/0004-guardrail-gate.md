# 0004. Guardrail gate behind a subprocess contract

- Status: accepted
- Date: 2026-11-29

## Context

`apply` writes the changes and `validate` runs the checks it was handed, so acceptance rests on the agent running its own homework: nothing compares the commits against a rule set the agent cannot edit, and nothing notices a test that was skipped, narrowed or weakened to turn a red run green. A diff-scoped gate closes that hole, but the gate is one tool's implementation while the skill is copied into many repositories that must keep working without it. Skill version: 0.0.5.

## Decision

- The gate is an **external binary behind a subprocess contract**, never a library. `scripts/workflowlib/guard.py` probes it (`shutil.which`, then `gate --help` with a list argv), builds argv and reads one JSON result. Foundation never imports it, so `scripts/` keeps its 3.9+ stdlib-only promise even when the gate needs a newer interpreter.
- The skill **probes and never installs**, and no script, reference or asset names a source URL, a host, an account or a version. The pin is repo data: `guard: {pin, source, strict}` in the repo's own `.agents/foundation.json`, read tolerantly. `ci-guard` survives only as the default binary name and the documented reference implementation of the contract.
- **One human approval, at `assess`**: the user approves the items plus an autonomy block (level, approver, attempt cap, write and command allowlists, whether `apply` may commit); every later stage is unattended. Consent-before-writes holds because what is approved is the plan and its bounds, not each step.
- **`apply` is the only committer**, with bounded argv: `git add -- <file>` and `git commit -m`, local only, never a push, `--amend`, `-a` or `--no-verify`. **`guard` only verifies**: it stages, commits, amends and pushes nothing, and computes a clean tree and a non-empty range itself instead of trusting a payload.
- **The verdict is recomputed every round and never tracked.** The result lives under the gitignored `.agents/artifacts/guard/gate.json`; a fresh clone has no guard evidence and reports that rather than remembering an old pass. Cross-machine durability comes from CI re-checking the same commit range.
- **Unavailable is never a pass.** An absent binary, a failed probe, a timeout, a dirty tree or an empty range end the run blocked with a reason. Exit `0` accepts, exit `2` is a tool fault (one retry with the identical argv, then blocked), exit `3` routes the violations, and the tampering route stops the run at any round.
- The **`guard` stage runs in 0.1.0** between `apply` and `validate`, with a bounded repair edge back to `apply`.

## Consequences

- Any implementation of the contract can replace the gate without a code change: an argv shape, the JSON result and exit `0`/`2`/`3`. `references/guardrails.md` states the contract, the routes, the preconditions and the degrade table.
- The autonomous loop depends on an installed tool. Probe-and-degrade is the honest failure mode: a missing gate blocks a run that declared invariants, which is a setup failure the user fixes, not a green run.
- Rejected, each with its reopen condition:
  - **Vendoring the tool** under `scripts/`: it imports the gate's interpreter floor and rule logic into a public skill and duplicates rule ids that then drift. Reopen if the gate publishes a stdlib-only subset at the skill's floor.
  - **Installing from a personal repository** in a script, asset or workflow: it encodes one operator's account in a shared skill and breaks for everyone else. Reopen if the gate ships a public package, and even then as a documented manual step.
  - **Tracking `guard.last`** in the decisions record: a verdict in a policy file is transient state a later round can rewrite, and a stale pass outlives the tree it described. Reopen if an offline auditor needs durable "who accepted what" that a CI run URL cannot carry.
  - **CI-only enforcement**: it survives the agent but gives the loop no repair signal, so every failure arrives after the run has ended. Reopen only if the harness cannot run the binary locally.
- Landed (0.0.7): the `guardrails` capability id, its evidence globs and the scaffolding in `assets/guard/`. The audit reaches `configured` from those files and `enforced` only when a `guard` task runs something other than a placeholder.
- Landed (0.1.0): the `guard` stage in `ORDER`, its payload and its bounded repair edge; the rendered ledger and task
  manifest; the verdict artifact under `.agents/artifacts/guard/gate.json`; the flags coupling; and
  `assets/guard/ci-guardrails.yml`. `validate` needs an accepted artifact for `outcome: complete`.
- Deferred: per-repo rollout beyond this skill, and any second implementation of the contract. `strict` is
  read and reported but nothing acts on a pin mismatch yet.
