# Plan 98c4

Worq plan agent · round 3 · 2026-11-24

## Request

Owner request (verbatim): "Read .agents/artifacts/additions.md Then create a plan to update this skill. Follow /agent-instructions for any agent facing semantics."

Repo: /home/joshsimon/Projects/pi-skills/foundation — this repo IS the `foundation` skill. Clean main. Deliverable: a plan file under .agents/plans/ plus a short report. Do not modify skill code.

Read first: .agents/artifacts/additions.md (the proposal under evaluation), SKILL.md, README.md, docs/architecture.md, docs/adr/*, .agents/foundation.json (recorded decisions incl. must_not_change), references/*.md, assets/*, scripts/audit.py, scripts/validate.py, scripts/workflow.py, scripts/workflowlib/*.py, tests/*.py. Also read /home/joshsimon/.agents/skills/agent-instructions/SKILL.md — the standing semantics for all agent-facing text (minimum sufficient, semantic over procedural, each rule a distinct purpose, recursive sufficiency/subtraction review). Every proposed SKILL.md clause, stage prompt, reference rule, or new agent instruction must obey it.

Verify current behavior cheaply, record evidence: run the stdlib unittest suite (mise run check or python3 -m unittest discover -s tests) and exercise workflow.py start / done --stage discover on a temp root. The additions doc admits its test run timed out and asserts specific defects. Confirm or refute each with file:line evidence, not by inheriting the claim: (a) audit.py detects file presence not functionality; (b) logging-health has no deterministic evidence; (c) capability definitions and discovery patterns are separate; (d) validate.py is syntax-only; (e) secret detection is filename-only; (f) git failure indistinguishable from empty result; (g) stateless stages don't enforce prior approval; (h) --root not propagated to stage checks; (i) declined items treated as permanently settled; (j) mise templates contain placeholder commands; (k) validation can finish with failures. Note actual test output.

The plan must decide and justify these, with the doc's 80/20 list as input, not gospel:

1. Scope now vs explicitly deferred: which of sections 3–11 / priorities 1–8 land in this change; call out over-engineering risk and any conflict with recorded must_not_change (SKILL.md frontmatter/interface, stateless CLI, Python 3.9+ stdlib-only, read-only audit/validate, assets templates).
2. Capability model: flat CAPABILITIES → declarative registry with assurance levels (detected/configured/verified/enforced). Where it lives, how steps.py and audit.py consume it under stdlib-only/3.9, how tests assert it, and whether per-domain files (doc §10) beat one registry file.
3. Architecture enforcement (doc §3): what the skill requires of target projects (declared modules+rules; ecosystem-native tools such as import-linter, dependency-cruiser, ArchUnit, OpenAPI, JSON Schema), how audit discovers it, how validate/CI enforces it. Stay out of universal-DSL territory.
4. Task contracts (doc §4): standardize setup/dev/check/test/build/verify (+arch/release/deploy/smoke) on existing runners (mise/Make/just); how audit distinguishes a real task from a placeholder; deployment stays separately authorized.
5. Discovery boundary: keep file+git discovery; decide whether external read-only adapters (doc §5) are in scope now. At minimum require missing/unknown/inaccessible to be distinct in audit output and prompts.
6. Continuous modes (doc §11): audit/bootstrap/reassess/drift. Decide whether drift.py + LLM-free CI usability lands now; if so define its deterministic contract (inputs, JSON shape, exit codes) with a stdlib-only implementation.
7. Profiles (doc §8): adopt composable profiles or keep kind+maturity? Justify; profiles must activate capabilities, not impose stacks.
8. Semantic rewrite: SKILL.md and steps.PROMPTS currently prescribe procedures. Rewrite as outcomes plus the decisions that matter, keep the 5 stages, fold in the doc's recursive questions (§9) and the overarching completion question. Show the proposed SKILL.md text and exact prompt deltas.
9. Decision record: update .agents/foundation.json (accepted/declined/deferred ids), add ADR(s) for consequential choices, bump version 0.0.1 per /home/joshsimon/.pi/agent/AGENTS.md — note this repo has no VERSION file; decide whether to add one.
10. Tests/verification: exact new/changed tests per changed script (registry load, assurance validation, --root propagation, drift JSON and exit codes, placeholder detection), plus an end-to-end proof that the updated skill still runs start → done stages → DONE, and cheap negative tests.

Output .agents/plans/<slug>.md with: goal and observable success, current-behavior findings with evidence, decided scope and explicit non-goals, ordered work packages (file-by-file, smallest sufficient change), drafted agent-facing text (SKILL.md, stage prompts, reference deltas), risks, and a verification checklist with exact commands. Keep it lean and outcome-focused: no procedural filler, no restating the additions doc.

Report back: plan path, the decisions you made with the alternative you rejected, and any open question that is genuinely user-owned (e.g. how far architecture enforcement should go now).

## Summary

Round 4: owner-repaired after round 3 review, restructured around one authoritative specification (§4); every other section points at it, and no prose is duplicated between criteria, decisions, work packages and the checklist.

Five root-cause repairs:
1. **Record ids are their own namespace.** `decisions-record` is a record id (`.agents/foundation.json` accepted; `steps.py:16,123` already exempts `RECORD`), so all registry cross-validation of `accepted/declined/deferred` is gone. Record validation = six required fields, extras allowed (`maturity_target` unaffected).
2. **One classification axis.** `LADDER = none<detected<configured<enforced` is the only comparable axis; `unavailable` and `n/a` are markers outside it. The audit derives all but `n/a`; the agent may set `n/a` only for ids it also lists in `approved`, may repeat `unavailable` only where the audit said so, and may never exceed the derived ladder level, with no "name a file" escape. Assess payload is `{level, evidence}` per id; `tests/test_workflow.py`'s attached-stage tests change shape from `status` to `level`, stated explicitly.
3. **Registry entry is `{id, outcome, evidence, enforced_by}`, 14 ids** — `domain`, `applies_when`, assurance prose and `task-contracts` are gone; the audit emits `outcome` with each level.
4. **Task names stated, templates untouched.** Required = `setup`, `test`, `lint` (+`build` with a packaging manifest); `dev/check/arch/verify/release/deploy/smoke` reported, never missing. Result: the template and this repo both pass, and `assets/` stays byte-identical.
5. **Root invariant stated once**, in SKILL.md; prompts keep `--root .`. WP0 keeps the `/tmp/other` → `--root /tmp/fx` probe and adds the reverse, pinned as a test because it cannot flip an exit code.

Also: `git.available` is top-level information; the one exception is that a tracked `.env*` file caps `secrets-excluded`; §8's owner question removed (D4 decides); the end-to-end proof writes `.agents/foundation.json` before `done --stage apply` and materializes every payload from a real audit; VERSION stays 0.0.1 in the single ADR 0003. Kept as confirmed: findings (a)-(k) with citations, `--root` propagation, evidence states, placeholder detection, the SKILL.md body and prompt rewrite, and D4's delegation rule.

Owner decisions on the last review pass, applied directly to §4: `enforced_by` is stated per id (None for ten of fourteen, because the audit cannot infer their wiring); wiring counts only when the task's command names the declared tool, so a generic `check` wires nothing; runner parsing is specified for mise/just/make/npm by line scan; `n/a` requires the id in `approved`; and the `assets/` edit is dropped, keeping templates byte-identical.

## Criteria

- `mise run check` and `python3 -m unittest discover -s tests -v` pass: the 21 existing tests (with the attached-stage tests updated to send `level`) plus the new registry, audit-derivation, root, record and negative tests.
- Registry ids are unique kebab-case and number 14; audit output keys == registry keys == the workflow's capability set. Record ids are not checked against the registry, and a record holding `decisions-record` in `accepted` validates.
- `LADDER` is ordered none<detected<configured<enforced and is the only axis the cap is defined on; `unavailable` and `n/a` are markers outside it. The audit derives `unavailable` only where it declares no file evidence (`logging-health` today); assess accepts `unavailable` only where the audit said so, accepts `n/a` only for ids in `approved`, and otherwise rejects any level above the fresh audit's.
- audit emits the resolved root, `git {available, commits|null, dirty|null, error}`, and `tasks` per runner (`mise`/`just`/`make`/`npm`, in that precedence); git facts appear only at top level, except that a tracked `.env*` file caps `secrets-excluded` at `detected`.
- An echo task shows placeholder true; a capability whose only signal is a placeholder task is detected; a missing required name (setup/test/lint, or build when a packaging manifest exists) caps `one-command-setup` and `tests-lint` at detected and is reported, never a failure; `assets/` stays byte-identical.
- From an unrelated cwd, `done --stage discover --root <missing>` exits 1; check_discover passes the run's root to `audit.py` and raises on a report whose root differs from it; the tracked-.env case shows the check auditing the requested root rather than the cwd. No other guard is added.
- architecture-boundaries derives configured with declared config only, enforced with config plus arch/check wiring, detected with wiring only, none with neither.
- Record validation requires kind, maturity, decisions, accepted, declined, updated and allows extra keys; apply rejects an approved id absent from accepted and a changed path outside the root.
- validate requires outcome complete|failed and rejects complete when validate.py reports failures, so a run cannot print DONE with failures.
- End-to-end stateless run in a temp repo — record written before apply, every payload materialized with real ids — reaches DONE and writes only .agents/foundation.json.
- SKILL.md frontmatter is byte-identical; it states the completion question once, four invariants with distinct purposes, and the root invariant once; no agent-facing text names the registry.
- VERSION contains 0.0.1; ADR 0003 records the registry, the single level axis, delegated enforcement, the two id namespaces and the deferred adapters/profiles/drift; docs/architecture.md and README mention registry.py and no drift; tests/test_imports.py proves scripts stay stdlib-only and execute no project code.

## Decisions

### D1

- **Choice:** Registry, derived levels, task names, delegated architecture enforcement, semantic rewrite, docs/record/VERSION land; profiles, external adapters, drift checking and extra templates are non-goals with reopen conditions.
- **Basis:** Spec §3; the deferred items have no consumer in a local-only, solo-maintained skill (.agents/foundation.json:7-8).
- **Alternative:** Adopt the full additions doc (profiles, adapters, drift, new templates).
- **Tradeoff:** Operating and deployment surfaces stay partly out of sight.
- **Revisit:** When a CI consumer, a remote, or a second maintainer appears.

### D2

- **Choice:** One module `scripts/workflowlib/registry.py` with 14 ids (the 13 plus architecture-boundaries); entry = {id, outcome, evidence, enforced_by}.
- **Basis:** Two stdlib Python consumers; one module removes the definition/pattern drift named by finding (c) with no parse surface. The tasks block already represents task contracts, so a second id would duplicate it.
- **Alternative:** Per-domain JSON files under capabilities/, and a separate task-contracts id.
- **Tradeoff:** One file to touch for any capability change.
- **Revisit:** Above roughly 30 entries or with independent domain maintainers.

### D3

- **Choice:** One ladder none<detected<configured<enforced plus two markers, unavailable and n/a; audit derives all but n/a; the agent may set n/a only for ids it lists in approved and may never exceed the derived ladder level.
- **Basis:** The audit cannot execute, so a derived floor plus an agent claim is two axes where one suffices; an escape hatch above the floor is unverifiable and invites ritual.
- **Alternative:** Keep status plus a self-reported assurance ladder, with a 'name a file' escape above the derived level.
- **Tradeoff:** A demonstrated outcome reads the same as an automated one; the difference lives in the prose evidence.
- **Revisit:** If projects need a demonstrated-outcome level, which requires executing checks and so changes the read-only contract.

### D4

- **Choice:** Enforcement is required of the project and performed by its ecosystem-native tool wired into a task or CI step; the audit derives architecture-boundaries from declared config plus that wiring.
- **Basis:** Read-only scripts cannot run a checker, and the doc warns against a universal DSL; wiring is inspectable.
- **Alternative:** Ship a foundation-owned architecture schema with a stdlib import-graph checker.
- **Tradeoff:** A repo with no suitable tool records a gap instead of gaining a check.
- **Revisit:** If several target ecosystems prove unserved, or the owner asks the skill to run checks.

### D5

- **Choice:** Required names are setup, test, lint, plus build when a packaging manifest exists; dev/check/arch/verify/release/deploy/smoke are reported when present and never missing. `assets/` is not edited at all.
- **Basis:** The templates are in must_not_change (.agents/foundation.json:9) and their declared names (assets/mise.toml:9-21, assets/ci.yml:14-17) already cover setup/test/lint/build; a copied template still needs real commands, which classification now exposes.
- **Alternative:** Rewrite assets/mise.toml to drop the echo placeholders, or require all ten contract names.
- **Tradeoff:** The placeholder heuristic is textual and can be fooled.
- **Revisit:** If a copied template still yields silently green CI in a real project.

### D6

- **Choice:** File+git discovery only; git facts (available, commits, dirty, error, tracked-env warnings) are top-level information; per-capability level 'unavailable' means the audit cannot judge from files. External adapters deferred.
- **Basis:** audit.py:48-53 and validate.py:19-22 already collapse git failure into empty results; capability evidence is file-based (audit.py:21-43), so mixing git facts into it would import the ambiguity the finding names.
- **Alternative:** Add provider adapters now, and derive capability evidence from git facts.
- **Tradeoff:** Operational facts outside the repo stay interview questions.
- **Revisit:** When a target project's answer depends on hosting state and the owner authorizes reading it.

### D7

- **Choice:** No drift checker and no CI-time comparison; the record plus audit output is the state.
- **Basis:** No CI exists in this repo and .agents/foundation.json:7-8 defers it for lack of a validation target, so the contract would go unexercised.
- **Alternative:** Ship drift.py with a JSON shape and exit codes for CI.
- **Tradeoff:** Evidence loss is noticed only when someone runs the workflow.
- **Revisit:** When a CI consumer or a second maintainer needs divergence detection without reading a report.

### D8

- **Choice:** Stay stateless. The run's root reaches every check, checks reject a report for another root and require non-empty capabilities, and apply's approved ids must appear in the record's accepted.
- **Basis:** flow.py:48-53 runs any named stage's check with no history, and must_not_change forbids state; root equality, non-empty capabilities and approved-versus-accepted are checkable without memory.
- **Alternative:** Persist an approval manifest so stage order becomes enforceable.
- **Tradeoff:** A determined agent can still run stages out of order; skipped stages are not caught.
- **Revisit:** If must_not_change is relaxed to allow a state file.

### D9

- **Choice:** No profiles; applicability is the `n/a` level, which the assess check accepts only for ids the user approved.
- **Basis:** Applicability is already recorded per repository and per approval as n/a; a taxonomy adds names, not evidence.
- **Alternative:** Adopt library/application/service/stateful/public-facing/regulated profiles.
- **Tradeoff:** No preset bundles.
- **Revisit:** When users ask for preset bundles or two repos need the same non-obvious subset.

### D10

- **Choice:** SKILL.md keeps its frontmatter and carries the driving steps, the single completion question, four invariants and the root invariant; each stage's recursive question lives once in its prompt; no agent-facing text names the registry.
- **Basis:** Capability text now reaches the agent through audit output; duplication drifts and spends attention twice. The governing spec asks for minimum sufficient, semantic guidance, one purpose per rule.
- **Alternative:** Repeat the capability list and assurance criteria in SKILL.md, and let prompts carry prose criteria.
- **Tradeoff:** SKILL.md alone does not list capabilities.
- **Revisit:** If review shows an agent reading only SKILL.md can miss an outcome.

### D11

- **Choice:** Record ids are their own namespace (capability ids and record ids never cross-validated); record validation requires the six fields and allows extras; VERSION holds 0.0.1 once, recorded in ADR 0003.
- **Basis:** `.agents/foundation.json` accepted holds `decisions-record` and steps.py:16,123 exempts RECORD explicitly, so the two namespaces are already separate; the registry version and second ADR existed for the cut drift checker.
- **Alternative:** Validate record ids against the registry, add 0004, and store a registry version.
- **Tradeoff:** Record ids can drift from the registry silently; one longer ADR.
- **Revisit:** If a second consequential decision arrives that does not belong in 0003.

## Assumptions

- Placeholder detection stays textual (echo/true/no-op commands, TODO/placeholder/here strings, latest-pinned tools) because TOML parsing must remain optional on Python 3.9/3.10 (ADR 0002:17).
- Existing capability ids keep their spelling so past records stay readable; only architecture-boundaries is added.
- 'build when build artifacts exist' is decided by a packaging manifest (package.json, pyproject.toml, go.mod, Cargo.toml, pom.xml), not by inspecting outputs.

## Detail

# foundation: one registry, derived levels, delegated enforcement, semantic rewrite

## 1. Goal and success

Stop treating configuration presence as capability; require each target project to enforce its own declared architecture and task contract; state the skill's agent-facing rules as outcomes. Success is the verification checklist in §6 passing, on unchanged must_not_change constraints (`.agents/foundation.json:9`): SKILL.md frontmatter, stateless CLI, Python 3.9+ stdlib-only, read-only audit/validate, assets templates.

Findings below are static reads unless marked **[runtime]** (verified by Main this session: `python3 -m unittest discover -s tests` → 21 tests, OK, 1.088s; registry-vs-audit id parity). The additions doc's "test run timed out" is refuted here.

## 2. Findings

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| a | audit detects presence, not functionality | confirmed | `scripts/audit.py:90` builds evidence from globs; `:102-103`; `assets/mise.toml:9-23` echo tasks count as `one-command-setup` evidence. |
| b | logging-health has no deterministic evidence | confirmed | `scripts/audit.py:41` = `[]`. **[runtime]** only id with empty evidence. |
| c | capability definitions and discovery patterns are separate | confirmed structurally; values in sync today | `scripts/workflowlib/steps.py:18-32` vs `scripts/audit.py:21-43`; **[runtime]** identical 13-id sets, untested. |
| d | validate is syntax-only | confirmed with qualification | `scripts/validate.py:39-43` parse-only; two convention checks at `:77-82`, `:84-85`. |
| e | secret detection is filename-only | confirmed | `scripts/validate.py:84`, `scripts/audit.py:72-77`. |
| f | git failure indistinguishable from empty result | confirmed | `scripts/audit.py:48-53` returns `None`; `:94-96` → `repo:false, commits:0, dirty:false`; `:74-75` → `warnings: []`. `scripts/validate.py:19-22` → `[]`; `:56` treats empty output as failure; `:59` near-dead. |
| g | stateless stages don't enforce prior approval | confirmed | `scripts/workflowlib/flow.py:48-53`; `steps.py:132-142`. |
| h | `--root` not propagated to stage checks | confirmed, worst | `steps.py:87-88` hardcodes `'--root', '.'`; `:133` reads `Path(DECISIONS)` from cwd; `workflow.py:31` resolves a root that never reaches the checks. |
| i | declined items treated as settled forever | confirmed | `steps.py:58` only says "do not re-propose"; `check_apply:138` does not validate `deferred`. |
| j | mise templates contain placeholder commands | confirmed | `assets/mise.toml:9-23`; with (a) and `assets/ci.yml:14-17`, a copied template is green CI. |
| k | validation can finish with failures | confirmed | `steps.py:145-152` only requires failures to appear in `remaining`; `advance:164-165` returns `None` regardless. |

Also: the discover audit result is discarded (`steps.py:96`); `tests/test_workflow.py:15` derives its fixture from `steps.CAPABILITIES`; `tests/test_imports.py:10,51` hardcodes the module set; `cli.py:1` and `storage.py:3` still say "saaw".

## 3. Scope and non-goals

In: registry; derived levels; file+git evidence with explicit git availability; placeholder detection; task names; architecture-boundaries; `--root` propagation; record namespace; completion/failure outcome; SKILL.md and prompt rewrite; ADR 0003, docs, README, VERSION.

Non-goals: no drift checker or CI-time comparison (no consumer: no CI here, `.agents/foundation.json:7-8`; revisit on a CI consumer or second maintainer); no profile taxonomy (n/a already records applicability); no external adapters; no stateful mode or approval manifest; no `verified` level (the audit cannot execute); no foundation architecture DSL; no new assets and no edits under `assets/`; release/deploy tasks reported, never run.

## 4. Specification (authoritative)

Every other section points here; shapes and rules are stated once, and this is the only place edits should land.

### 4.1 Registry — `scripts/workflowlib/registry.py` (new)

```
LADDER        = ('none', 'detected', 'configured', 'enforced')   # ordered; the cap lives on this axis
MARKERS       = ('unavailable', 'n/a')                            # outside the ladder, never comparable
TASK_REQUIRED = ('setup', 'test', 'lint')      # plus 'build' when a packaging manifest exists
TASK_REPORTED = ('dev', 'check', 'arch', 'verify', 'release', 'deploy', 'smoke')  # never 'missing'
REGISTRY = {id: {'outcome': str, 'evidence': [globs], 'enforced_by': [names] | None}}
```

14 ids: the 13 existing ones unchanged, plus `architecture-boundaries` (`evidence`: boundary-config globs — `.importlinter`, `.dependency-cruiser.*`, arch-unit test files, `openapi*.y*ml`, `**/schema/*.json`). `task-contracts` is not an id: the `tasks` block of the audit report is its representation, and `one-command-setup` consumes it.

`enforced_by` per id (None where the audit cannot infer enforcement — that absence is the honest answer, not a gap in the spec):

| id | enforced_by |
|---|---|
| tests-lint | `('test', 'lint')` |
| architecture-boundaries | `('arch', 'check')` |
| all ten others | None |

A name in `enforced_by` resolves only to a non-placeholder task that actually does that job: `tests-lint` needs `test`/`lint` running a real runner, and `architecture-boundaries` needs a task whose command names the declared boundary tool or config. A generic `check` or `make check` wires nothing. Otherwise the entry stays at `configured`, and for the ten entries with `enforced_by: None` the ceiling is `configured` by construction.

### 4.2 Audit output — `scripts/audit.py`

```json
{"root": "/abs/path",
 "git": {"available": true, "commits": 12, "dirty": false, "error": null},
 "warnings": ["tracked env file: .env"], "files": 87, "stacks": ["python"],
 "decisions_record": true,
 "tasks": [{"runner": "mise",
            "found": [{"name": "test", "command": "pytest -q", "placeholder": false}],
            "missing": ["lint"]}],
 "capabilities": {"runtime-versions": {"outcome": "...", "level": "configured",
                                       "evidence": ["mise.toml"], "note": "mise.toml pins python"}}}
```

Derivation, per capability, in one pass:

1. **Marker.** `unavailable` if the entry declares no file evidence (`logging-health` today) or the tree cannot be read. Nothing else is judged in that case, and the agent may not replace it with a ladder level — the check rejects that. `n/a` is never derived.
2. **Ladder**, in order:
   - `none` — patterns exist, nothing matched, no `enforced_by` wiring visible.
   - `detected` — something exists that proves nothing: matched files whose only task commands are placeholders; wiring without declared config; a `one-command-setup`/`tests-lint` entry whose required task name is in `tasks.missing`; `secrets-excluded` where a tracked `.env*` file is present.
   - `configured` — a non-placeholder file or task exists.
   - `enforced` — configured **and** `enforced_by` is wired per §4.1 (non-placeholder task whose command names the artefact).

The assess check compares ladder positions only; `unavailable` and `n/a` are never compared.

`architecture-boundaries`: config only → `configured`; config + named wiring → `enforced`; wiring only → `detected`; neither → `none`.

Task reading, one block per runner found, precedence `mise` → `just` → `make` → `npm`, by line scan (no TOML/JSON parser needed): `mise.toml`/`.mise.toml` `[tasks.NAME]` with `run = "..."`; `justfile` `NAME:` recipe; `Makefile` `NAME:` target's first recipe line; `package.json` `"scripts"` key and command. `missing` lists required names no runner declares; a name satisfied by either runner is satisfied.

Placeholder heuristic (textual, stated in `note`): command matching `^\s*(:|true|echo\b)` or containing `TODO`/`placeholder`/`here`; tool version pinned `latest`. Notes cite names, not command text. Git facts stay top-level information except the tracked-`.env` cap on `secrets-excluded`; no other level depends on them.

### 4.3 Stage payloads and checks — `scripts/workflowlib/steps.py`, `flow.py`

| stage | payload | check |
|---|---|---|
| discover | `{kind, maturity, mode}` | audit runs with the run's root; reject when the report's `root` ≠ that resolved root, or when audit exits non-zero; enum checks as today |
| interview | `{questions_asked, decisions}` | unchanged (0–5, object) |
| assess | `{mode, capabilities: {id: {level, evidence}}, approved, run}` | every registry id present; `level ∈ LADDER ∪ MARKERS`; `n/a` only for ids in `approved`; `unavailable` only where the audit derived it; otherwise reject a ladder level above the derived one; non-empty `evidence`; `approved ⊆ registry ids ∪ {'decisions-record'}`; audit mode allows only `decisions-record` |
| apply | `{changed, approved}` | record is valid JSON with the six §4.4 fields; `payload['approved'] ⊆ record['accepted']`; `changed` non-empty and every path inside the root |
| validate | `{changed, passed, remaining, outcome}` | three lists; `outcome ∈ {'complete','failed'}`; `complete` rejected when `validate.py` reports failures |

`_run(script, root)` passes `[sys.executable, SCRIPTS/script, '--root', str(root)]`; `DECISIONS` resolves under `root`. `DONE_MSG` → `'DONE: report the outcomes and their evidence, then stop for review.'`

### 4.4 Decision record — `.agents/foundation.json`

Required: `kind`, `maturity`, `decisions`, `accepted`, `declined`, `updated`. Extra keys allowed and required by nothing (`maturity_target`, `deferred`, and an optional `levels: {capability id: level}` written by `apply` for the capabilities it established).

Capability ids and record ids are separate namespaces: `accepted`/`declined`/`deferred` are record ids (`decisions-record` is one by definition) and are never validated against the registry, which already exempts `RECORD` at `steps.py:16,123`.

### 4.5 Root invariant

One statement, in SKILL.md: drive every command from the project root; `--root` exists to point a run at another tree, and stage checks reject a report whose resolved root differs from the run's. Prompts therefore keep `--root .` and are read as "from the project root": a stage message never carries a root of its own. Each check receives the run's root and the record is read from it.

### 4.6 Governing rule for agent-facing text

`/home/joshsimon/.agents/skills/agent-instructions/SKILL.md` (715B): minimum sufficient instructions for a competent agent; state the outcome and the decisions that matter; semantic guidance over prescribed procedure; each rule a distinct purpose; weigh brevity against ambiguity and consequence; review recursively for sufficiency ("could following these still miss the outcome?") and subtraction ("what can be removed without changing behaviour?").

Applied: the completion question appears once; each stage's recursive question appears once, in its prompt; no agent-facing text names the registry; capability text reaches the agent through audit output. WP4's gate runs the sufficiency and subtraction review on the drafted text.

## 5. Agent-facing text

### 5.1 `SKILL.md` body (frontmatter byte-identical)

```markdown
From the project root, drive the run with `scripts/workflow.py` (`python3` on Linux/macOS, `python` on Windows):

1. `start`; run each printed stage as its own execution (fresh subagent when available), passing on the results it needs.
2. Run the printed `done --stage S`, piping JSON when asked; repeat until `DONE`.

`interview` and `assess` talk to the user; run them in the main context.

Run every command from the project root; `--root` points the run at another tree, and each stage check rejects a report whose root is not the run's. `scripts/audit.py` prints the capability list with the outcome, evidence and level each one currently reaches; `scripts/validate.py` checks changed files. Both only read and never execute project code.

## What makes a run complete

A run is complete when this question has no consequential unanswered part:

> What failure could still occur in developing, deploying, operating or evolving this project, that its foundation does not address?

Each stage is that question narrowed, and its prompt carries its own form.

## Rules for every stage

- Evidence, not presence. The audit derives at most `configured` from a file or task and `enforced` from named wiring. You may set `n/a`, and only for items the user also approves; otherwise never a level above what the audit derives. A placeholder command or a check nobody runs establishes nothing.
- Outcomes over tools. Recommend a tool only to close a gap, prefer what the project already uses, and give the smallest change that closes it.
- The user decides. No file is written before the user approves specific items in `assess`; a declined item stays declined until the user reopens it.
- Stay inside the sandbox. Never run repository scripts, tasks, hooks or installers you have not read; never provision paid infrastructure, deploy, touch production, rotate secrets or destroy resources. Release and deploy tasks are reported, never run.
```

### 5.2 Prompt deltas (`steps.PROMPTS`)

```python
'discover': (
    'Run `scripts/audit.py --root .` (read-only) and read the files it lists; do not run project code. '
    'Decide `kind` (greenfield: little or no code or history; brownfield) and `maturity` (prototype, mvp, '
    'production) by the consequences of failure, not by size, and take `mode` from the user\'s request: audit '
    'reports only, plan also offers approved changes. Then answer its own question: what relevant part of the '
    'project is unaccounted for — surfaces the audit cannot see (running services, hosting, external '
    'dependencies), capabilities it marked unavailable, tasks it reports missing, and files whose content '
    'contradicts the evidence. Send `{"kind": "...", "maturity": "...", "mode": "..."}`.'
),
'interview': (
    f'Read `{DECISIONS}` if it exists. Treat a recorded decision as settled while the conditions that produced '
    'it still hold; reopen one only when you can name the changed condition, the audit could not see the '
    'evidence, or the user asks. Answer its own question: which open decision would materially change the '
    'foundation — what is being built, who operates it, what it must never do, which costs, approvals and '
    'compliance limits apply, what must not change. Ask only what the repository and the record cannot answer, '
    'at most five, in one batch. Send `{"questions_asked": N, "decisions": {"topic": "answer"}}` with every '
    'decision, recorded and new.'
),
'assess': (
    'Read `references/greenfield.md` or `references/brownfield.md` per `kind`. For every capability the audit '
    'reports, keep its level, set `n/a` where it does not apply and list that id in `approved`, and give the evidence behind either — the '
    'audit\'s level is the floor, and the smallest fix that closes a gap is worth more than a better tool. '
    'Answer its own question: which foreseeable failure is not prevented, detected or recoverable. Order gaps '
    'by the failure each leaves open and what closing it costs, using the project\'s existing tooling and '
    'ecosystem-native checks before anything the skill would add. Then ask the user which items to apply, '
    f'whether to record the decisions (`{RECORD}`, writes only `{DECISIONS}`), and which of their commands '
    '`validate` may run. Send `{"mode": "audit|plan", "capabilities": {"<id>": {"level": "...", '
    '"evidence": "..."}, ...}, "approved": ["<id>", ...], "run": ["command", ...]}`.'
),
'apply': (
    'Read `references/greenfield.md` or `references/brownfield.md` per `kind`. Establish only the approved '
    'outcomes: one reviewable change each, in the project\'s existing conventions, starting from `assets/` where '
    'a template fits and adapting it. Leave nothing that only looks done: every task or config you add works or '
    'fails loudly. Write the decisions record with `kind`, `maturity`, `decisions`, `accepted`, `declined`, '
    '`deferred` and `updated`, and a `levels` entry for each capability you established, merging any existing '
    'record. If the record is the only approved item, write only the record. Send `{"changed": ["path", ...], '
    '"approved": ["<id>", ...]}` with the ids you wrote.'
),
'validate': (
    'Run `scripts/validate.py --root .`, only the commands the user approved in assess, and review `git diff`. '
    'Answer its own question: what evidence is missing that could invalidate the claim of completion. Report '
    'each claim with its evidence and every check that failed, was skipped or could not run; a run that ends '
    'with failures is `failed`, not complete. Send `{"changed": [...], "passed": [...], "remaining": [...], '
    '"outcome": "complete|failed"}`.'
),
```

### 5.3 References and template

- `references/greenfield.md`: tasks named `setup`, `test`, `lint` (plus `build` once artifacts exist) with real commands, never `echo`; CI runs the same names a developer runs; one added line: "Declare modules and allowed dependencies in the ecosystem's own tool (import-linter, dependency-cruiser, ArchUnit, JSON Schema, OpenAPI) and wire it into `check`; a diagram alone is documentation, not enforcement."
- `references/brownfield.md`: "Map the task names onto the runner the repository already uses; a name with no real command is a gap, not a capability." and "Do not propose a boundary checker the toolchain cannot support in-repo; record the gap instead."
- `assets/`: untouched, byte-identical — the placeholder statement lives in the references, so `must_not_change` (.agents/foundation.json:9) holds literally.

## 6. Work packages and verification

Each package names files and points at §4 for shapes; nothing is restated.

**WP0 — baseline (no changes).** `mise run check`; then the two probes below, recorded in the change report.

```sh
mkdir -p /tmp/fx /tmp/other && cd /tmp/fx && git init -q && printf 'SECRET=1\n' > .env && git add .env

# (i) missing root: today passes by auditing the cwd; after the fix, exit 1
cd /tmp/other && python3 <skill>/scripts/workflow.py --root /tmp/no-such-root done --stage discover \
  <<< '{"kind":"brownfield","maturity":"prototype","mode":"plan"}'; echo "exit=$? (expect 1 after fix)"

# (ii) wrong tree: today's check audits /tmp/other and never sees /tmp/fx's warning
cd /tmp/other && python3 - <<'PY'
import json, subprocess, sys
sys.path.insert(0, '<skill>/scripts')
from pathlib import Path
from workflowlib import steps
print('duplicate of check: run with the requested root and inspect the report')
PY
```

Probe (ii) cannot flip on exit code, because both trees audit cleanly. It is pinned as a test instead: `check_discover` must call `_run` with the requested root (assert the captured argument) and must raise on a report whose `root` differs from it. No empty-capabilities guard is added — a failed audit already exits non-zero.

**WP1 — registry (§4.1).** New `scripts/workflowlib/registry.py`; delete `CAPABILITIES` (`steps.py:18-33`) and `EVIDENCE` (`audit.py:21-43`); `audit.py` gains the `sys.path` bootstrap from `workflow.py:13-17`. New `tests/test_registry.py`: ids unique and kebab-case, audit keys == registry keys == steps keys. `tests/test_imports.py`: `registry` in `LOCAL` and in the no-local-imports list, with `steps → {registry}` allowed.

**WP2 — audit (§4.2).** Rewrite evidence building, add `tasks`, derived levels, placeholder heuristic, explicit git record; keep `walk`, `matches`, `MANIFESTS`. `tests/test_audit.py`: rewrite the evidence test against the new shape; add non-repo root (`git.available` false, `commits` null), echo task (`placeholder` true, capability `detected`), real command (`configured`), named wiring (`enforced`) versus a generic `check` (`configured`), a Makefile-only and a justfile-only fixture, two runners coexisting, this repo's `mise.toml` satisfying the required names, a tracked `.env` capping `secrets-excluded` at `detected`, `logging-health` `unavailable`, and the four architecture-boundaries derivations.

**WP3 — checks, root, record (§4.3–4.5).** `steps.py`, `flow.py` (pass `root` through `_step` `:38-45` and both `done` paths `:52,:58`), `cli.py:1` and `storage.py:3` residue. `tests/test_workflow.py`: fixture from the registry; **the attached-stage tests change shape from `status` to `level`**; add the root tests from WP0(ii), the missing-root exit-1 test, assess rejecting a level above the derived one and an `n/a` id outside `approved`, apply rejecting an unaccepted id and an outside path, validate rejecting `complete` with a failing changed file.

**WP4 — text (§5).** Apply §5.1–5.3, then run §4.6's sufficiency and subtraction review over the final text and re-read for any mechanism the agent does not need.

**WP5 — docs and record.** `VERSION` = `0.0.1` (one place, no constant in code). `docs/adr/0003-capability-registry-and-derived-levels.md`: registry, single level axis, delegated enforcement, the two id namespaces, deferred adapters/profiles/drift with reopen conditions, version 0.0.1. `docs/architecture.md`: `registry.py` in components; invariants gain "levels are derived, never asserted above the floor" and "the skill requires enforcement, it does not perform it"; no drift node. `README.md`: layout row for `registry.py`, the version, the deferred line. `.agents/foundation.json`: `accepted` gains `architecture-boundaries`; `ci-checks`/`dependency-updates` stay deferred; `declined` gains `external-adapters` and `profiles`; prose stays under `decisions`.

**Verification checklist (run in order).**

```sh
mise run check && python3 -m unittest discover -s tests -v
python3 -c "import sys; sys.path.insert(0,'scripts'); from workflowlib.registry import REGISTRY; print(len(REGISTRY))"   # 14
cat VERSION                                                                                                              # 0.0.1
python3 scripts/audit.py --root . | python3 -c "import json,sys; r=json.load(sys.stdin); print(r['root'], r['git']); print(r['tasks']); print({k:v['level'] for k,v in r['capabilities'].items()})"

# end-to-end, every payload materialised with real ids
R=$(mktemp -d); cd "$R"; git init -q
printf '[tools]\npython = "3.14"\n[settings]\nlockfile = true\n[tasks.setup]\nrun = "make setup"\n[tasks.test]\nrun = "make test"\n[tasks.lint]\nrun = "make lint"\n' > mise.toml
mkdir -p .agents && printf '{"kind":"brownfield","maturity":"prototype","decisions":{},"accepted":["decisions-record"],"declined":[],"updated":"2026-11-06"}\n' > .agents/foundation.json
git add -A && git -c user.email=t@t -c user.name=t commit -qm init
python3 <skill>/scripts/workflow.py --root . start
python3 <skill>/scripts/workflow.py --root . done --stage discover <<< '{"kind":"brownfield","maturity":"prototype","mode":"plan"}'
python3 <skill>/scripts/workflow.py --root . done --stage interview  <<< '{"questions_asked":0,"decisions":{}}'
python3 - <<'PY' > assess.json
import json, subprocess, sys
rep = json.loads(subprocess.run([sys.executable, '<skill>/scripts/audit.py', '--root', '.'],
                                capture_output=True, text=True).stdout)
caps = {i: {'level': c['level'], 'evidence': c['note'] or c['outcome']}
        for i, c in rep['capabilities'].items()}
print(json.dumps({'mode': 'plan', 'capabilities': caps, 'approved': ['decisions-record'], 'run': []}))
PY
python3 <skill>/scripts/workflow.py --root . done --stage assess < assess.json
python3 <skill>/scripts/workflow.py --root . done --stage apply \
  <<< '{"changed":[".agents/foundation.json"],"approved":["decisions-record"]}'
python3 <skill>/scripts/workflow.py --root . done --stage validate \
  <<< '{"changed":[".agents/foundation.json"],"passed":[],"remaining":[],"outcome":"complete"}'; echo "exit=$? (expect DONE)"
```

Negative probes, each expected exit 1: `--root` pointing at a missing directory; record missing at apply; `approved` id absent from `accepted`; a level above the derived one; `complete` with a failing changed file.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Registry grows into a taxonomy nobody reads. | Each entry must state `outcome` in one sentence and carry evidence globs; review rejects entries with no consumer. Revisit at ~30 entries. |
| Derived levels overstate a matching file with no real content. | `configured` requires a non-placeholder command where tasks exist; nothing above it without visible wiring; the agent cannot claim above the floor. |
| Placeholder heuristic misfires. | Advisory, documented in the audit `note`; it caps a level but never fails a stage. |
| `--root` propagation surfaces latent failures. | WP0 baseline first; the new checks are assertions, so anything that fails was already broken. |
| Statelessness still permits out-of-order stages. | Documented in ADR 0001's consequences; the enforced property is root and approval consistency. |
| Rewrite drops a rule that mattered. | Subtraction review removes only rules whose absence changes no outcome; stage semantics and sandbox rules survive in meaning. |
| architecture-boundaries unreachable for some stacks. | `detected`/`none` with a recorded gap is a valid outcome; the capability never blocks a run. |

