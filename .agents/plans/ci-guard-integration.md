# Plan: ci-guard integration plan

Worq plan agent · final revision after review · 2026-11-29

## Request

Goal: integrate the `ci-guard` gate tool into the `foundation` agent skill so a coding harness runs end-to-end autonomously, with ci-guard as the substrate for BOTH planning and validation. Deliver (a) a short trade-off brief that settles the architecture, then (b) a phased integration plan. No code changes.

USER'S ASK (verbatim): "Id like to brainstorm and plan an integration plan into this skill. The goal should be fully autonomous e2e for coding harness using CI tool for planning and validation."

CONTEXT — verified by Main; re-read files and cite file:line.

A) Target skill: /home/joshsimon/Projects/pi-skills/foundation
- SKILL.md invariants: evidence not presence (level ladder), outcomes over tools, THE USER DECIDES (no file written before the user approves items in `assess`; a declined item stays declined until reopened), stay inside the sandbox (never run unread repo scripts/tasks/hooks/installers; no paid infra/deploy/secret rotation; release+deploy reported, never run). VERSION 0.0.1.
- scripts/workflow.py: CLI start/status/done/abandon; MODE='stateless'; prints "STEP: X" + PROMPT; `done` reads a JSON payload on stdin, runs the stage check, advances.
- scripts/workflowlib/steps.py: ORDER=['discover','interview','assess','apply','validate']; PROMPTS dict; CHECKS dict; `advance()` is static (assess→apply only if `approved` non-empty, else finish; validate always finishes). DECISIONS='.agents/foundation.json', RECORD='decisions-record'.
- scripts/workflowlib/registry.py: 14 capabilities, each {outcome, evidence globs, enforced_by task names}; LADDER=('none','detected','configured','enforced'), MARKERS=('unavailable','n/a'); TASK_CAPS/BOUNDARY_WIRING heuristics.
- scripts/audit.py: read-only; derives levels from file+task text, never executes project code; prints JSON {root, git, tasks, capabilities{id:{outcome,evidence,note,level}}}.
- scripts/validate.py: read-only; parses only changed vs HEAD + untracked files (JSON/TOML/YAML), ADR title check, committed-.env check; prints {changed,checks,failed}; exit 1 on failures; degrades to `skipped` when a parser is missing.
- references/{greenfield,brownfield}.md; assets/{mise.toml,ci.yml,renovate.json,adr-template.md}; docs/architecture.md + docs/adr/0001-0003; tests/ unittest (`mise run test`, `mise run lint`); ruff target py39, line-length 120, rules E4,E7,E9,F. Note tests/test_imports.py hardcodes LOCAL={'cli','flow','registry','steps','storage'} and a stdlib allowlist, so any new workflowlib module must be added there.
- Hard constraints: scripts stay Python 3.9+ stdlib-only; audit/validate never execute project code; stateless (no run state); SKILL.md frontmatter is a stable interface.

B) Tool: /home/joshsimon/Projects/Anti-Patterns — package `ci-guard` v0.1.8, private repo sij0sh/ci-guard, pinned by git tag, Python 3.11+, zero runtime deps.
- `gate --base --head [--manifest --test-report --mutation-report --mutation-cmd]`: 4 fail-fast stages over `git diff base..head`; JSON GateResult {status, exit_code, base_ref, stages, violations[{stage,rule_id,severity,file,line,message,route}], mutation_summary}. Exit 0 pass, 2 for stage1-3 errors, 3 for mutation fail. Stage4 auto-skips without a report/command. Routes: reject_to_worker | prune_or_migrate | escalate_tampering | review_mutants.
- rule ids: DIFF_PROTECTED_SUITE, DIFF_RUNNER_CONFIG_TAMPER, DIFF_SKIP_OR_FOCUS, DIFF_ASSERTION_DROP, DIFF_BUGFIX_NO_TEST/NOT_RED_ON_BASE/PATCH_FAILED; AST_ZERO_ASSERTION/TAUTOLOGY/MOCK_SUT/MOCK_CEILING/SWALLOWED_EXCEPTION/PRIVATE_COUPLING/SYNTAX_ERROR; INV_ZOMBIE_REF/INV_UNCOVERED/INV_TIER_MISMATCH/INV_UNEXECUTED; MUTATION_SURVIVOR/THRESHOLD_FAILED/RUNNER_FAILED.
- Plan-side artifacts it consumes: `.harness/invariants.yaml` (id,status,severity,enforcement required|advisory,verification unit|contract|property|e2e,statement,rationale,code_paths,superseded_by), test tags `@inv INV-x` + `@tier`, `flags.json` (owner/permanent/expires_at; `sync-flags --lang ts|py` generates typed unions), task manifest (type feature|bugfix|refactor, allow_test_edit, test_command, protected_globs, runner_config_globs).
- `init --trigger both|pr|push --hook --force` scaffolds .dependency-cruiser.cjs, knip.json, tach.toml, flags.json, .harness/invariants.yaml (advisory INV-EXAMPLE-001 so day one passes), .github/workflows/ci-guardrails.yml (4 jobs; per-event diff-base resolution; refuses empty/vacuous/same-commit ranges; private-repo install via CI_GUARD_TOKEN), .githooks/pre-push (skips if binary absent; CI_GUARD_SKIP/CI_GUARD_BASE_REF escape hatches).
- Verified locally: /home/joshsimon/.local/bin/ci-guard exists; `PYTHONPATH=src python3 -m ci_guard.cli gate --base HEAD~1 --head HEAD` on the ci-guard repo passes. Install path is private-repo + PAT, so fresh machines/CI need setup.

PART 1 — TRADE-OFF BRIEF (~80 lines, table + prose; do not restate context)
Settle each with recommendation, rejected alternative, and reopen condition:
1. Package relationship: external pinned install (pipx/uvx) vs vendored subset under foundation/scripts (offline zero-setup but ~2k duplicated lines and a 3.11 floor vs the 3.9 promise) vs submodule vs "emit configs, require the binary". Weigh zero-setup, private-repo auth, drift, stdlib-only.
2. Autonomy contract: what "fully autonomous e2e" means here, where the single human checkpoint sits given consent-before-writes, and the precise bounds (mode names, approver, attempt cap, write-path allowlist, command allowlist).
3. Whether the invariant ledger IS the plan, or a separate plan manifest is required; what a plan looks like as data and how it stays honest when implementation diverges.
4. The stage-graph change (validate can no longer always end the run): new ORDER, advance() semantics, repair back-edge, max rounds, per-stage `done` payload schemas.
5. Failure semantics: exit 0/2/3 and each `route` → retry | stop | escalate; the single machine-readable acceptance artifact the harness reads.
6. Brownfield ratchet so the first autonomous run is not a wall of red.
7. Executing project code under autonomy (today foundation never does without approval): how command consent is obtained; skipped-with-reason vs fail when no test/mutation runner exists.
8. Loop venue: harness-local (agent + pre-push) vs GitHub Actions workflow_dispatch (bot branch + required check) — one or both, and the minimum the other side needs.
9. Version/provenance: single place the ci-guard pin lives, foundation VERSION bump, a probe for binary+version, and how degradation is reported without ever going silently green.
10. Source of truth: Anti-Patterns canonical + foundation integrates, or foundation absorbs. Cheaper option and what breaks.

PART 2 — INTEGRATION PLAN (~120 lines)
Phased, each phase independently shippable and verifiable: exact files to add/change in /home/joshsimon/Projects/pi-skills/foundation (paths), the new/changed function contracts in steps.py/registry.py/audit.py/validate.py plus any new module (e.g. scripts/workflowlib/guard.py), new reference and asset files, SKILL.md/README/docs/adr updates, test additions (unittest, stdlib-only, naming style of tests/), and the acceptance check per phase that proves it (command + expected observable). Include a rollout/migration note for existing runs and a rollback per phase. Order phases so the skill keeps working with ci-guard absent.

Do not write code. Do not modify any file outside /home/joshsimon/Projects/pi-skills/foundation/.agents/plans/. Save the plan to /home/joshsimon/Projects/pi-skills/foundation/.agents/plans/ci-guard-integration.md and answer inline with the decision summary + phase list.

## Summary

Final plan: 4 must-fixes + 4 confirms.

Settled: (1) ci-guard stays an external tag-pinned binary called as a subprocess; foundation never imports it, so the py3.9+ stdlib-only promise holds. (2) One human checkpoint: assess approves plan items plus an autonomy block (level, approver, attempt_cap, allowlists). (3) The approved plan (extra keys in .agents/foundation.json, ADR 0003:16) is source of truth; .harness/invariants.yaml and the task manifest are rendered views. (4) New stage guard between apply and validate, with a bounded repair edge back to apply; rounds ride the payload because the mode is stateless.

MF1 dirty tree: gate diffs commits only (git_diff.py:67) while stage 3 scans the worktree (stage3_ledger.py:52), so uncommitted edits would pass stages 1/2/4 vacuously. apply is the only committer (git add / git commit as argv under command_allow; no --amend/--no-verify/-a, no push); guard verifies and never mutates. check_guard computes porcelain-empty, HEAD != base and head == HEAD itself, never trusting the payload; failure is blocked with reason dirty-tree|no-commit, never skipped/pass; a payload claiming pass exits 1. Tests cover both.

MF2: no --version exists (cli.py:117-123); probe = shutil.which then gate --help exit 0, version via importlib.metadata, null when unreadable and still available.

MF3: flags in scope; guard runs check-flags when flags.json exists: exit 1 -> prune_or_migrate -> escalate, exit 2 -> blocked; sync-flags runs in apply.

MF4: artifact stays ephemeral under gitignored .agents/artifacts/; no verdict is tracked — rerunning the guard reproduces it, and cross-machine durability comes from the CI run over the same range.

Confirms: v0.1.8 is a real tag (Anti-Patterns README is stale at 0.1.7; the skill restates no version, the pin is repo data); enforced_by=('guard','check') needs no audit change (audit.py:180-195,197-206) but only for a non-placeholder task; Phase 4 adds an opt-in real-binary ledger test (load_yaml_or_json, stage3_ledger.py:29) that skips with a printed reason; tests/test_workflow.py needs no id change (ids come from audit output); only tests/test_registry.py asserts the set.

Phases 0-6: docs/ADR, inert probe, capability+payloads, guard stage+graph+clean-tree, render/run/flags, install/CI, rollout; each ships with ci-guard absent.

Assumption: the ci-guard contract is Main-verified, not re-verified here; Phase 1 re-confirms field names.

# ci-guard integration into foundation

Deliverable for .agents/plans/ci-guard-integration.md. Target tree: /home/joshsimon/Projects/pi-skills/foundation. No code here; this document fixes contracts, phases and acceptance.

---

## Part 1 — Trade-off brief

| # | Decision | Recommendation | Rejected | Reopen when |
|---|---|---|---|---|
| 1 | Package relationship | External binary behind a subprocess boundary; the skill **probes** PATH and never installs, so nothing under scripts/ names a repo, a URL or an account | Install commands that point at a personal repo; vendoring ~2k lines under scripts/; git submodule | The gate ships a public wheel or distro package, or a target repo asks the skill to install it (documented as a manual step, never code) |
| 2 | Autonomy contract | One checkpoint: assess approves plan items + an autonomy block (incl. commit); everything after runs unattended | Agent self-declares autonomy; per-step human confirm | Change policy needs a second approval before apply |
| 3 | Ledger vs plan | Approved plan (extra keys in .agents/foundation.json) is source of truth; .harness/invariants.yaml + task manifest are rendered views | Invariant ledger IS the plan | ci-guard grows a first-class plan object carrying files and order |
| 4 | Stage graph + commit boundary | Add one stage guard between apply and validate; bounded repair edge to apply; apply is the only committer, guard only verifies a clean tree at HEAD != base | Separate plan+verify stages; gate inside validate; orchestrator-commits | Agent harness gains its own transactional commit layer |
| 5 | Failure semantics | One artifact .agents/artifacts/guard/gate.json, recomputed every round and never tracked; exit 0 accept, 2 one fixed retry then blocked, 3 route-mapped; preconditions dirty-tree / no-commit -> blocked; check-flags wired in | A tracked `guard.last` verdict in .agents/foundation.json (transient state in a policy file); parsing stdout prose; treating exit 2 as a code failure | An offline auditor needs "who accepted what" and a CI run URL is not sufficient evidence |
| 6 | Brownfield ratchet | Ratchet base = commit recorded at discover; ledger advisory-first; existing debt recorded deferred | Whole-repo baseline file with waivers | Target repo clean and user wants strict from day one |
| 7 | Project code under autonomy | Deny-by-default argv allowlist approved in assess, no shell, every spawn logged; missing runner -> blocked | Infer mise run; treat a skipped stage as green | A task runner exposes signed dry-run plans |
| 8 | Loop venue | Harness-local is the loop; GitHub Actions is the backstop that outlives the agent (init --trigger pr) | CI-only; pre-push-only | PR-time repair bots wanted; repo has no CI |
| 9 | Version/provenance | The pin is repo data, not code: `guard.pin` in the repo's record, read tolerantly and centred nowhere; probe = `gate --help`; unavailable is never pass | A version literal in scripts/ (couples a public skill to one tool's tag); pin restated in docs + workflow + lockfile; --version probe | The gate publishes a version flag or signed releases |
| 10 | Source of truth | The **gate contract** is the interface (argv, GateResult JSON, exit 0/2/3); ci-guard is one reference implementation behind it, so no skill file names a private host, repo or account | Foundation absorbs one tool's rule logic (fork); naming a private package as required | A second gate adapter exists and the contract needs a version field |

### Resolved by the operator

Public skill, many repos, no machine- or account-specific coupling. These four answers bind every phase below.

| Open question | Answer in force |
|---|---|
| private install + CI_GUARD_TOKEN | The skill never installs and names no source: it probes PATH, and when the tool is absent it blocks with the command the operator should run. A repo may set `guard.source` in its own record; a token is then that repo's business, documented in references/guardrails.md, never required by the public skill. |
| `guardrails` capability + version | Accepted: 15th capability in Phase 2, VERSION 0.0.3 -> 0.1.0 at Phase 6. |
| may `apply` commit | Yes, bounded: `git add -- <file>` and `git commit -m "foundation: <id>"`, local only; no push, no `--amend`, no `-a`, no `--no-verify`. |
| durable verdict | Recomputed, not stored: `.agents/artifacts/guard/gate.json` only, no `guard.last`. Validity across machines comes from the CI run re-checking the same range. |

Portability rules that bind every phase: no home path, token file name, `owner/repo`, host name or account in scripts/, references/, assets/ or SKILL.md; docs use placeholders. A `test_no_operator_specifics` scan added in Phase 5 enforces it.

**1. Package relationship.** The skill's promise is Python 3.9+ stdlib-only (ADR 0002:12, README:39), mechanically enforced by tests/test_imports.py:61-64 against a stdlib allowlist and the per-module import edges at :51-59. ci-guard is 3.11+ with a private-repo install. A subprocess boundary keeps both promises true: nothing under scripts/ gains a 3.11 import, and the 3.11 floor applies only to the optional gate stage. Vendoring forfeits exactly the property the import test protects and duplicates rule ids that will drift. Cost accepted: the operator installs the tool; the skill only probes and degrades (decision 9), so an absent binary blocks honestly instead of breaking the run, and public source never has to point at a private package.

**2. Autonomy contract.** "Fully autonomous e2e" = from start to a machine-readable verdict with no human input after the single assess approval. That keeps SKILL.md:28 (no file written before approval) intact: the human approves a plan and its bounds, not each step. Bounds, recorded in the decisions record (extra keys allowed, ADR 0003:16): level (supervised|unattended), approver (non-empty when unattended), attempt_cap (1-5, default 3), write_allow (globs within plan-item files plus RECORD), command_allow (argv lists within the existing run list, steps.py:139-140), and commit {allowed, message_prefix}. apply/guard refuse any write or spawn outside those sets. release, deploy and smoke stay never-run (registry.py:10, SKILL.md:29).

**3. Ledger vs plan.** Two artifacts, one source. Invariants answer "what must always hold"; a plan answers "what changes once, in what order, proven how". Collapsing them makes the ledger churn per task and forces superseded_by to do plan work. So the approved plan is authoritative and guard.py renders it into .harness/invariants.yaml (rows whose verification names a runnable check) and into one ci-guard task manifest per item. Honesty under divergence: every repair appends revisions[] {round, rule_id, files, reason}; no item disappears silently — dropping an item is only legal by adding it to declined, which "stays declined until the user reopens it" (SKILL.md:28). The rendered ledger records status: proposed|active|retired.

**4. Stage graph and the commit boundary.** ORDER becomes ['discover','interview','assess','apply','guard','validate']. advance() (steps.py:184-191) is replaced by a NEXT table: assess -> apply only when approved is non-empty (unchanged), apply -> guard, guard -> validate on accept, guard -> apply on a repairable route while round < attempt_cap, guard -> None on escalate_tampering, on a blocked precondition or at cap, validate -> None. Because the mode is stateless (ADR 0001:12; flow.py:52-53 builds state from --stage alone), the round counter cannot live on disk: guard's payload carries round and history, and check_guard enforces 0 <= round <= attempt_cap and len(history) == round, so a loop cannot spin silently.

The commit boundary is part of this decision, because ci-guard gate diffs **commits only** — git_diff.py:67 runs `git diff --unified=0 base..head` — while stage 3 scans the **working tree** (stage3_ledger.py:52, repo_root.rglob). An autonomous loop that edits files and never commits therefore gets a vacuous pass on stages 1, 2 and 4 while stage 3 sees uncommitted tags: the worst possible asymmetry, green because nothing was compared. Rule: **apply commits, guard verifies and never mutates the repo.** apply stages and commits one item at a time, message `foundation: <item-id> <outcome>`, via argv entries in command_allow (`git add --`, `git commit -m`); `--amend`, `--no-verify`, `-a` and any push are excluded, so the pre-push hook cannot be bypassed by the tool that is supposed to be checked. check_guard then computes the preconditions itself rather than trusting the payload — the same stance as re-running the audit in check_discover (steps.py:92-95) and re-deriving levels in check_assess (steps.py:122): `git status --porcelain` must be empty, HEAD must differ from base, and head must equal HEAD. Failure is `status: blocked` with reason dirty-tree or no-commit — never skipped, never pass — and a payload claiming pass under either condition is rejected with exit 1. Foundation never pushes; the harness pushes after accept, and the CI required check re-verifies the same range. docs/architecture.md:23 ("validate always ends the run") and the mermaid edges at :11-14 both change.

**5. Failure semantics.** One artifact the harness reads, never prose: .agents/artifacts/guard/gate.json, holding the raw GateResult plus foundation's envelope {schema, run, gate, decision, reasons, gaps, flags}. Mapping: preconditions unmet -> blocked (dirty-tree / no-commit); exit 0 -> accept; exit 2 -> error, exactly one retry with identical argv (a transport/tool fault, not a code fault), then blocked; exit 3 -> per-violation route: reject_to_worker -> one repair round, prune_or_migrate -> escalate, review_mutants -> escalate with the mutation report attached (an agent cannot judge mutant equivalence), escalate_tampering -> stop immediately, no repair. It is the only verdict: gitignored, recomputed by any later round, and never remembered — a fresh clone has no artifact and therefore no guard evidence, which is reported as not-evidenced, never as a pass.

Flags are in scope for 0.1.0, not dropped from the guardrails evidence list: when flags.json exists, guard also runs `ci-guard check-flags flags.json` (cli.py:135-143, flags.py); exit 1 (expired TTL or missing owner) maps to prune_or_migrate -> escalate, exit 2 (malformed or unreadable file) -> blocked. The regenerating half, `sync-flags --lang ts|py`, runs in apply under the argv allowlist whenever a plan item touches flags.json; guard only verifies, so the gate stage stays read-only. Dropping the limb instead would force flags.json out of the evidence globs and leave a scaffolded artifact unchecked — more inconsistency than one argv and one mapping costs.

**6. Brownfield ratchet.** The gate already scopes to `git diff base..head`, so the ratchet is base selection, not a waiver file: discover records the run's starting commit in the record's guard.base, and all later rounds keep it — a repair round can only add commits to that range, never move the base forward. Day one the ledger is advisory (seed row like ci-guard's INV-EXAMPLE-001, so the first run passes), INV_UNCOVERED rows start advisory, and pre-existing debt becomes deferred entries in the decisions record rather than a red wall. Landing a repo with 200 violations is a failure of this rule, not of the tool.

**7. Project code under autonomy.** Today the skill never runs project code unless the user approved a command (SKILL.md:29, steps.py:60). Under autonomy that becomes: command_allow holds exact argv (lists, never shell strings, shell=False), guard.py refuses anything else before spawning, and every spawn is appended to the artifact with cwd, exit code and duration. Test and mutation runners come from the plan item's check, not from guessing `mise run test`. When no runner exists stage 4 auto-skips and mutation_summary reports it; foundation computes gaps, and a run with ledger rows of verification unit|property and no runner is blocked with reason no-test-runner — skipped-with-reason is reported, never green.

**8. Loop venue.** Harness-local owns the loop because only there can a repair round happen: guard runs `ci-guard gate` and routes failures back to apply. GitHub Actions owns the non-negotiable gate because it survives the agent: `init --trigger pr` publishes .github/workflows/ci-guardrails.yml with per-event diff-base resolution and refuses vacuous or same-commit ranges — required-check material. Minimum each side needs: harness needs the binary, the pin, argv and the base; CI needs the pin in the workflow, CI_GUARD_TOKEN, and the per-event base. The pre-push hook is belt-and-braces (it skips when the binary is absent) and never the acceptance path, since `--no-verify` bypasses it — hence the exclusion of `--no-verify` from command_allow.

**9. Version/provenance.** The pin is repo data, never code: `guard.pin` lives in the repo's own record, where a borrowed skill cannot hardcode one tool's tag, and references/guardrails.md, the CI asset and the mise task all say "the pin in your record" instead of restating it. A test asserts that no version literal, repository URL, host name or home path appears under scripts/, references/ or assets/. There is no --version flag — `ci-guard --version` exits 2 with "the following arguments are required: command" (cli.py:117-123) — so probe is shutil.which, then [path, 'gate', '--help'] must exit 0, then the version is read opportunistically from importlib.metadata / pip show. A present binary with an unreadable version is available with version: null, not a mismatch; only a failed `gate --help` is unavailable. Every guard payload carries {available, path, version, match}, unavailable is a distinct enum value, and it ends the run blocked whenever the plan declared invariants. VERSION goes 0.0.1 -> 0.1.0 when the stage ships; SKILL.md frontmatter is untouched.

**10. Source of truth.** The gate contract is what foundation codes against: an argv shape, a JSON result with {status, exit_code, base_ref, stages, violations, mutation_summary}, and exit codes 0/2/3. ci-guard is the reference implementation, documented as such; no skill file names a private host, repository, token file or home path — that is the public-distribution test. foundation owns a thin adapter (~150 lines: probe, argv build, render, read result) and no rule logic, so rules evolve in whichever gate a repo installs and foundation's surface stays small enough to keep py3.9-clean. What breaks: the autonomous promise depends on an installed tool — accepted, with probe-and-degrade as the honest failure mode.

---

## Part 2 — Integration plan

Ordering rule: every phase leaves the skill fully working with ci-guard absent, and no phase changes SKILL.md's frontmatter.

### Phase 0 — Contract freeze (docs only, no behavior)
**Add** docs/adr/0004-guardrail-gate.md (external probed gate behind a contract, guard stage, one approval, apply-commits/guard-verifies, recomputed artifact), references/guardrails.md (stage order, gate contract, routes, exit codes, artifact paths, degrade table, how to install or swap a gate).
**Change** SKILL.md (+1 bullet under "Rules for every stage": the gate stage exists, requires a committed range, and degrades — never turns green), README.md (stage table row, layout), docs/architecture.md (component list only; diagram waits for Phase 3).
**Acceptance:** `mise run check` green; `python3 scripts/workflow.py start` still prints STEP: DISCOVER and a 5-stage contract; `git diff --stat` touches only docs/, references/, SKILL.md, README.md.
**Rollback:** `git revert` — no runtime effect.

### Phase 1 — Probe and pin (guard.py, inert)
**Add** scripts/workflowlib/guard.py: TOOL = 'ci-guard' (a default binary name, not a source), PROTECTED_GLOBS, config(root) reading an optional `guard` block ({pin, source, strict} — absent is valid, malformed is a gap not a crash), probe(root), available(root), gate_argv(...), check_flags_argv(...). No version literal and no URL: the pin comes from the repo's record. probe returns {'available','path','version','pin','match','error'} and never raises: shutil.which, then [path,'gate','--help'] must exit 0 (there is no --version; cli.py:117-123), then importlib.metadata.version best-effort — absent means version: null with available: True. stdlib only.
**Change** tests/test_imports.py:10 (LOCAL += 'guard'), :57-59 (add guard to the no-local-imports set), plus an edge test asserting guard imports no sibling (no cycle into steps).
**Add** tests/test_guard.py (fake executable on a temp PATH, the style of tests/test_workflow.py:25-33): available-with-version, available-with-null-version, missing binary, gate --help exiting non-zero, garbage output, timeout.
**Acceptance:** `python3 -m unittest discover -s tests -v` green; `ruff check .` clean; with no binary, importing guard and calling probe('.') prints available: False and exits 0; with the real binary on PATH and `guard.pin` set to 0.1.8 in a fixture record, probe reports match: true.
**Rollback:** delete the module and the two test edits.

### Phase 2 — 15th capability + plan-as-data payloads
**Change** scripts/workflowlib/registry.py: new id guardrails after ci-checks, outcome "Diff-scoped gate enforces invariants, tests and architecture on every change", evidence ['.harness/invariants.yaml','flags.json','.githooks/pre-push','.github/workflows/ci-guardrails.yml'], enforced_by ('guard','check'). No audit.py change is needed: read_tasks collects every declared task from the runner file (audit.py:180-195) and runs_task special-cases only architecture-boundaries (audit.py:197-206), so a non-placeholder guard task reaches enforced; a placeholder one stays at configured because is_placeholder (audit.py:177-179, PLACEHOLDER:33) rejects it.
**Change** scripts/workflowlib/steps.py: check_assess accepts optional plan (items: id, capability in REGISTRY, outcome, files inside root — reuse the containment test at :162, invariants matching ^INV-[A-Z0-9-]+$, check (argv list or null), evidence) and optional autonomy (per brief 2, plus commit), cross-checked: command_allow subset of run, write_allow subset of plan files plus RECORD, commit.allowed implies git add/git commit present in command_allow and no --amend/--no-verify/-a. Backward-compatible tolerance: a payload omitting guardrails is filled from the audit-derived level for this minor version only (:114-116 today hard-fails a missing id).
**Change** references/greenfield.md, references/brownfield.md (ratchet, advisory-first, one commit per item, mirroring brownfield.md:10).
**Add** assets/guard/{invariants.yaml,task.json,flags.json,ci-guardrails.yml,pre-push} — gate scaffolding with `<your-pin>` placeholders, annotated generated.
**Change** tests/test_registry.py (id set/count — the only test that asserts the id set; tests/test_workflow.py:36-41 derives ids from audit.py output and needs no change), tests/test_workflow.py (autonomy missing approver rejected; plan item escaping root rejected; command_allow not in run rejected; commit without git argv rejected).
**Acceptance:** `mise run check` green; `python3 scripts/audit.py --root .` shows guardrails at configured here (evidence present, no guard task yet) and enforced in a fixture with a real guard task; assess payloads without the new keys still pass.
**Rollback:** revert the registry entry first (the only change later phases key off).

### Phase 3 — The guard stage and the new graph
**Change** scripts/workflowlib/steps.py: ORDER += 'guard'; PROMPTS['guard']; check_guard; advance() becomes a NEXT table with the guard edge and the repair back-edge.
check_guard computes preconditions before reading anything: `git status --porcelain` empty, base != HEAD, payload head == HEAD; on failure it accepts only status: blocked with reason dirty-tree|no-commit and rejects pass with exit 1. Then the payload: {round:int, base:hex, head:hex, status:'pass|fail|unavailable|error|blocked', reason, exit_code:0|2|3|null, violations:[{rule_id,route,file}], history:[[rule_id,...]], flags:{exit_code}, gaps:[str]}; invariants: exit_code==0 implies status=='pass' and no violations; exit_code==3 implies violations; round <= attempt_cap; len(history)==round.
**Change** docs/architecture.md:23,42 and the mermaid graph A->P->G->V with the repair edge G->P.
**Change** tests/test_workflow.py: test_apply_advances_to_guard, test_guard_accept_advances_to_validate, test_guard_repairable_returns_to_apply, test_guard_tampering_ends_run, test_guard_cap_ends_run, test_guard_requires_round, test_guard_dirty_tree_blocks_not_green (fake gate would exit 0 but an uncommitted file exists, so the run ends DONE with a blocked report and STEP: VALIDATE is never printed), test_guard_claims_pass_on_dirty_tree_fails (exit 1), test_guard_head_equals_base_blocks.
**Acceptance:** `done --stage apply` prints STEP: GUARD; `done --stage guard` with round 0 and route reject_to_worker prints STEP: APPLY; escalate_tampering prints DONE; round 3 at attempt_cap 3 prints DONE; a dirty tree with a would-pass gate prints DONE and never STEP: VALIDATE.
**Rollback:** revert — the stage disappears and apply -> validate resumes.

### Phase 4 — Render, run, flags, and couple validate
**Change** scripts/workflowlib/guard.py: render_invariants(plan, autonomy) -> str (pure text, **no YAML library**), render_task_manifest(item) -> dict, gate(root, base, head, argv) -> (code, GateResult), check_flags(root, path) -> (code, json), report(root, envelope) -> path under .agents/artifacts/guard/gate.json.
**Change** scripts/workflowlib/steps.py: check_validate reads the artifact; complete requires decision=='accept' and no gaps and no reasons (extends :174-177); check_guard calls check_flags when flags.json exists and applies the exit 1/2 mapping from brief 5.
**Change** scripts/validate.py: two pure checks — plan items reference ledger ids present in .harness/invariants.yaml (line scan for 'id:', no YAML parse; skipped when absent, per validate.py:6), and, when a guard artifact exists, its decision is internally consistent (accept implies exit 0 and no violations); no artifact means not-evidenced, printed, never a failure.
**Add** tests/test_guard.py::test_rendered_ledger_accepted_by_real_binary — opt-in: runs the real gate against a rendered ledger when the binary is present (proves the hand-rendered YAML against ci-guard's own load_yaml_or_json subset parser, stage3_ledger.py:29) and skips with a printed reason when it is not.
**Change** tests/test_validate.py, tests/test_workflow.py (blocked artifact plus complete -> exit 1 naming guard; expired flags.json -> escalate, malformed -> blocked).
**Acceptance:** with decision blocked, `done --stage validate` and outcome complete exits 1 quoting guard; a plan referencing INV-MISSING lands in failed from validate.py; `python3 scripts/validate.py --root .` still exits 0 in this repo; the opt-in test passes with the binary and skips cleanly without it.
**Rollback:** revert the check_validate hunk alone to restore permissiveness while keeping render/report.

### Phase 5 — Install, provenance, CI asset
**Change** references/guardrails.md (+ install matrix with placeholders: pipx/uvx/wheel/PATH, `<your-gate>` and `<your-pin>`, a token only for a private source, offline = absent), assets/guard/ci-guardrails.yml (final, per-event base resolution, pin read from the repo's record, install step that fails loudly when the tool is missing), assets/mise.toml (+ [tasks.guard] running the gate, non-placeholder so audit can reach enforced).
**Add** tests/test_guard.py::test_no_operator_specifics (scan scripts/, references/, assets/ and SKILL.md for `0.1.8`-style literals, `owner/repo`, host names and home paths).
**Acceptance:** `mise run check` green; the recursive grep for the literal in scripts references assets docs outside guard.py is empty; `python3 scripts/audit.py --root .` still exits 0 and reports guardrails from rendered evidence.
**Rollback:** revert the docs/assets; the code path is unaffected.

### Phase 6 — Rollout, VERSION, durable verdict, unattended smoke
**Change** VERSION -> 0.1.0 (from 0.0.3; each phase commit moves it 0.0.1 per AGENTS.md, this is the deliberate minor bump); docs/adr/0004 status -> accepted; README.md Status; .agents/foundation.json (accepted += guardrails; config only: guard {pin, source, base, strict:false} — no verdict, no last).
**Add** tests/test_workflow.py::test_unattended_run_with_fake_gate (stub ci-guard on PATH returning a canned GateResult; commits made by apply; asserts the chain discover to DONE needs no human input after assess) and test_absent_gate_ends_blocked_not_green.
**Acceptance:** those two tests pass; `mise run check` green; `python3 scripts/workflow.py start` output unchanged for a supervised user; after the fake-gate run .agents/artifacts/guard/gate.json holds decision accept and the tracked record is unchanged.
**Rollback:** revert; guardrails drops from accepted and the capability reads none again.

### Rollout / migration
Stateless (MODE, ADR 0001:12) means there is nothing on disk to migrate and no in-flight run to resume — a run that started on the old order simply never calls `done --stage guard`. The skill is copied wholesale into target repos, so scripts and prompts never split across versions; the only mixed case is a CI job pinning an older foundation commit, which sees the old ORDER because both ship together. Four interface bumps, three of them tolerant: the new registry id is back-filled from the audit for one minor version; plan/autonomy are optional and default to supervised (no commits, gate advisory); guard is a new stage from which an old orchestrator can simply stop at the validate output it understands; the one strictly stricter behavior is check_validate, which now refuses complete without an accepted artifact. Removing the registry back-fill is a 0.2.0 change. The artifact stays ephemeral under the gitignored .agents/artifacts/ (decision 5): committing raw machine output churns, and a transient verdict has no place in a policy file. Durability comes from the CI run, which re-verifies the same base..head range with the same pin, so the audit trail is the run URL and its required check, not a file the loop can rewrite. Rerunning the guard reproduces the verdict locally; nothing is remembered.

---

## Criteria

1. With no ci-guard binary, start through `done --stage validate` behaves exactly as today (same payloads, same exits).
2. With a fake gate installed, one assess payload carrying plan + autonomy drives the run to DONE with zero further human input, and .agents/artifacts/guard/gate.json exists with a decision.
3. outcome complete is refused whenever the artifact says blocked, any gaps or reasons remain, or a plan item references a missing invariant.
4. An escalate_tampering violation ends the run immediately, at any round.
5. Repair loops cannot exceed attempt_cap; a payload with round at or above the cap ends the run.
6. A dirty working tree or HEAD == base yields blocked with dirty-tree or no-commit and never reaches validate; a payload claiming pass under either condition exits 1.
7. When flags.json exists, an expired flag escalates and a malformed one blocks; neither can end complete.
8. scripts/ remains Python 3.9+ stdlib-only and tests/test_imports.py passes with guard added to its sets.
9. No version literal, repository URL, host name or home path appears under scripts/, references/, assets/ or SKILL.md — the pin is repo data; a present binary with an unreadable version still counts as available.
10. SKILL.md frontmatter is byte-identical before and after all phases.

## Decisions

Part 1's table is the decision record; each row carries its basis, its rejected alternative and its reopen condition. The four formerly user-owned questions are answered in "Resolved by the operator" above (probe-only and source-free, capability + 0.1.0, bounded commits, recomputed verdict) and bind every phase. Provisional and reversible by the execute agent: asset filenames under assets/guard/, prompt wording, and whether the CI asset is adapted from init output or written by hand.

## Assumptions

- Public distribution is a hard constraint: the skill is copied into many repos and shared publicly, so no file may encode one operator's account, paths or private packages. `ci-guard` survives only as the default binary **name** and the documented reference implementation.
- The ci-guard contract (flags, GateResult keys, exit 0/2/3, route names, init file list, 3.11 floor, check-flags/sync-flags) is Main-verified against the code but **not re-verified here** — this sandbox is root-scoped to foundation, so /home/joshsimon/Projects/Anti-Patterns and the binary are unreadable. Phase 1 re-confirms field names against src/ci_guard/ before any check keys off them.
- ci-guard has no --version; `gate --help` exits 0 and is the usable liveness probe.
- gate writes nothing into the target repo; only foundation writes .agents/artifacts/guard/.
- Target repos are git repos with a resolvable base commit; ci-guard refuses vacuous or same-commit ranges, so "no base" fails loudly rather than passing.
- ci-guard's task manifest accepts one item per run; if it is repo-global, render_task_manifest writes the union of approved items — a Phase 4 detail, not a phase change.

