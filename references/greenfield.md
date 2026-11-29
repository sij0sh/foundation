# Greenfield defaults

Goal: a clone runs `mise install`, `mise run setup`, `mise run dev`, `mise run test`, and CI runs the same tasks.

Day one (propose when the gap is missing):

- `mise.toml`: pinned runtime versions (no `latest`), `[settings] lockfile = true`, tasks `setup`, `dev`, `test`, `lint`, `build`. Create an empty `mise.lock` so mise fills it, and commit it. Git-ignore `mise.local.toml`. Each task runs a real command, never `echo`; `setup`, `test` and `lint` (plus `build` once artifacts exist) are the names a developer and CI both use.
- Declare modules and allowed dependencies in the ecosystem's own tool (import-linter, dependency-cruiser, ArchUnit, JSON Schema, OpenAPI) and wire it into `check`; a diagram alone is documentation, not enforcement.
- `compose.yaml` only when the app needs local services (Postgres, Redis).
- CI workflow that installs via mise and runs the mise tasks on pull requests.
- Migrations from the chosen framework's tool, only once a database is chosen.
- `docs/architecture.md` with a Mermaid diagram; `docs/adr/0001-*.md` recording the stack choice.
- `.gitignore` covering `.env*` except `.env.example`; `.env.example` lists variables without values.
- `.agents/credentials.yaml` as soon as the project needs any credential: one entry per variable, with owner, storage, scopes and rotation. `assets/credentials.example.yaml` is the shape; a `.env.example` variable the inventory never names fails `scripts/validate.py`.
- `renovate.json` once there is a remote host and CI to validate update PRs.

Only when a deploy target is chosen: OpenTofu (default) or Pulumi (team prefers general-purpose languages), with remote state and reviewed plans.

Defer unless a stated need demands it: Kubernetes, Helm, service meshes, GitOps controllers, platform portals, Dev Containers, OpenTelemetry, policy-as-code. Start as a modular monolith with one deployment path.

`assess` carries the plan as data: `plan.items` names each change with its capability, outcome, `files`, invariant ids, the `check` argv that proves it and the evidence it leaves, and `autonomy` bounds the run — level and approver, attempt cap, write and command allowlists, whether `apply` may commit. One approval covers the plan and its bounds; `apply` lands one commit per item, so a gate has a range of commits to diff.
