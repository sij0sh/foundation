# 0003. Capability registry and derived levels

- Status: accepted
- Date: 2026-11-24

## Context

Capability definitions lived in `workflowlib/steps.py` and discovery globs in `audit.py`, so the two drifted with nothing asserting they match. The audit reported file presence, which reads as a capability: an `echo` task counted as one-command setup. Assurance was a five-value status the stage checks accepted without reference to any evidence. Skill version: 0.0.1.

## Decision

- One registry, `scripts/workflowlib/registry.py`, holds the 14 capability ids with the outcome each states, the file evidence it accepts, and the task names that would enforce it (`None` where the audit cannot infer wiring). The audit and the stage checks both import it.
- One ordered axis, `none < detected < configured < enforced`, plus two markers outside it, `unavailable` and `n/a`. The audit derives the level from files and task text; it never executes anything. The agent may set `n/a` only for ids the user also approves, may repeat `unavailable` only where the audit derived it, and may never exceed the derived level.
- Enforcement is required of the target project and performed by its own tool wired into a task or CI step. The audit infers `enforced` only from visible, non-placeholder wiring that names the declared tool or config; a generic `check` wires nothing. The skill requires enforcement; it does not perform it.
- Required task names are `setup`, `test`, `lint`, plus `build` once a packaging manifest exists; `dev`, `check`, `arch`, `verify`, `release`, `deploy` and `smoke` are reported when present and never listed as missing. A missing or placeholder name caps the capability at `detected` and fails no stage.
- Capability ids and decision-record ids are separate namespaces. `accepted`, `declined` and `deferred` in `.agents/foundation.json` are record ids and are never validated against the registry; the record requires `kind`, `maturity`, `decisions`, `accepted`, `declined`, `updated` and allows extra keys.

## Consequences

- One file to edit for any capability change; the audit, the assess check and the record cannot disagree about which ids exist.
- A capability that a project demonstrates by hand reads the same as one enforced by a tool; the difference stays in the prose evidence the stage reports.
- Deferred, each with a reopen condition: external read-only adapters (a target project's answer depends on hosting state the owner authorizes reading), profiles (users ask for preset bundles, or two repos need the same non-obvious subset), and a drift checker (a CI consumer or a second maintainer needs divergence detection without reading a report).
- A repository with no suitable boundary tool records a gap instead of gaining a check; `detected` or `none` with the gap named is a valid outcome.
