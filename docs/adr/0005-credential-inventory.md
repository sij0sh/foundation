# 0005. Credential inventory

- Status: accepted
- Date: 2026-11-29

## Context

`secrets-excluded` was the weakest entry in the registry: outcome "Secrets kept out of Git", evidence a
list of filenames, `enforced_by: None`. A single `.gitignore` earned `configured` — on a skill whose own
rule is that presence is not evidence. Nothing asked which external services a project talks to, what
each credential may do, who owns it, where it lives, or how it is replaced when it rotates. Those
answers lived in conversations, if anywhere, and a rotation had no verification step. Skill version:
0.1.1.

## Decision

- Two capabilities, because exclusion and management are different claims. `secrets-excluded` stays and
  now requires more than a `.gitignore`: an env template or a scanner config, else `detected`. A new
  16th capability, `credentials-managed`, states "Every credential named, owned, scoped and dated in a
  committed inventory that holds no values", with evidence `.agents/credentials.yaml`, `.env.example`
  and `.env.sample`, enforced by a task named `secrets` or `check` whose command names a scanner
  (`gitleaks`, `detect-secrets`, `trufflehog`, `git-secrets`, `sops`, `secretlint`) or the inventory
  itself. A generic `check` wires nothing, as with `architecture-boundaries`.
- The inventory is `.agents/credentials.yaml`, committed, metadata only. Per credential: `purpose`,
  `owner`, `storage` (`env | ci-secret | secret-manager | sops | file`), `scopes`, `consumers`,
  `verify`, and exactly one of `rotation` (a cadence), `expires_at` (a date) or `permanent: true` with a
  `justification`. The field set is closed: a field with no meaning, such as `value`, is reported rather
  than read, so the record cannot become a place a secret is kept.
- `scripts/validate.py` checks it whole-tree and read-only, reading lines rather than YAML: required
  fields, the storage enum, the cadence shape, an expiry that has passed, and one-way coverage from any
  committed env template. An absent inventory is `skipped`, never a failure. Scope sufficiency is not
  checked: only the owner can judge it.
- Ownership and expiry reuse the shape the guard's flags already use (`owner`, `expires_at`,
  `permanent` plus `justification`, a checker exiting 1 on an expired date). One model, two artifacts.
- Rotation is the owner's act, in a stated order: create, place, verify with the recorded command,
  revoke, update `reviewed`. A harness may read with a credential; it never rotates, provisions or
  stores one, matching the sandbox rule in `SKILL.md`.
- `references/credentials.md` carries the review questions, the record shape and five handling rules
  taken from `scripts/ci_read.py`, which already implements them for the read-back token.

## Consequences

- Adding or rotating a credential is an edit to one entry plus `scripts/validate.py`; nothing else in
  the skill changes, and the check names what is missing.
- A repository with an inventory but no scanner task reads `configured`; it reaches `enforced` only when
  a task names a scanner or the inventory. No new dependency ships with the skill.
- `secrets-excluded` now reads `detected` for this repository, which has `.gitignore` and no template:
  accurate before, flattering before this change.
- Rejected: one combined capability (exclusion would keep masking management), values in the record
  (the record is committed and public), and bundling a secret scanner (a dependency and its update
  cadence for a check the project may already run).
- Deferred, each with a reopen condition: content-level scanning and git-history scanning as a second
  external adapter behind a subprocess contract (a project where a secret reached a commit despite the
  inventory), per-credential pre-commit hooks (a repository asks for them), and any automatic rotation
  (never: it is the owner's act).
