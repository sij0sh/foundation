# Brownfield rules

- Existing tools win. A gap is closed with what the repo already uses (asdf, nvm, Make, Dependabot, Terraform); propose replacing a tool only when it blocks a baseline outcome, and say what breaks if you do. mise reads `.tool-versions`, so consolidating there is additive.
- Task names: map `setup`, `test`, `lint` (plus `build` once artifacts exist) onto the runner the repository already uses; a name with no real command is a gap, not a capability.
- Record in `decisions` what must not change: deploy pipelines, integrations, public interfaces, developer workflows the user names.
- Infra: read `.tf`/state config only. Never run `plan`/`apply`, never touch remote state or production.
- Architecture: reverse-engineer a draft from code and config; mark it `Status: draft, inferred` until the user confirms. Do not propose a boundary checker the toolchain cannot support in-repo; record the gap instead.
- ADRs: capture decisions already visible in the code as `Status: accepted (retroactive)`; do not invent rationale, leave `Context` for the user when unknown.
- Onboarding: compare README steps with actual config and report mismatches; run them only with approval.
- Credentials: list the ones already in use by reading config and CI, then ask the owner what each may do and where it lives. The inventory records what you find; it never asks for a value, and a credential whose scope nobody can state stays a gap.
- Changes: one capability per change, each reviewable on its own; never reformat or reorder existing config.
- Plan: `assess` carries `plan.items` (capability, outcome, `files`, invariant ids, `check` argv, evidence) and the `autonomy` bounds — level and approver, attempt cap, write and command allowlists, whether `apply` may commit; `apply` lands one commit per item. Ratchet: the invariant ledger starts advisory, the base commit is the one recorded at discover and never moves forward mid-run, and existing debt is recorded deferred, never waived.
