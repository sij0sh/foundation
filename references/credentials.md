# Credentials

A project that talks to any service needs a credential. What matters is not that one exists, but that
someone owns it, knows what it may do, where it lives, and how it is replaced. This page is the review
process, the record shape, and the rules a harness follows when it handles one.

## The review

Four questions, answered per credential, before it is created rather than after:

1. **What may it do?** The narrowest scopes that still work. Read before write, one repo before all repos.
2. **Where does it live?** `env`, `ci-secret`, `secret-manager`, `sops` or `file` — chosen once and written down.
3. **Who rotates it, and when?** A cadence, or a hard date, or an explicit permanent with a reason.
4. **How do you know a rotated value works?** A command that proves it. Without one, rotation is a guess.

A credential nobody can answer these for is a gap, not a setup step. Report it and leave it to the owner.

## The record

`.agents/credentials.yaml`, committed, holds names and metadata only:

```yaml
SERVICE_TOKEN:
  purpose: read workflow runs back after a push
  owner: operator
  storage: env                 # env | ci-secret | secret-manager | sops | file
  scopes: actions:read         # or none
  consumers: [scripts/ci_read.py]
  rotation: 90d                # or expires_at, or permanent with a justification
  reviewed: 2026-11-29
  verify: mise run ci-read
```

Copy `assets/credentials.example.yaml` to start. A value in this file is the one failure the shape
prevents: the only fields with a meaning are metadata, so anything else — `value`, `token`, `password` —
is reported, not read. If a value ever reaches this file, the file is not the problem; the secret is
compromised and that is a rotation, not an edit.

`scripts/validate.py` checks it, whole-tree, and reports `credential inventory is complete`:

- every entry has `purpose`, `owner`, `storage`, `scopes` and `verify`, none of them still a `<placeholder>`;
- `storage` is one of the five;
- `rotation` is a cadence, and `expires_at` is `YYYY-MM-DD` — an expired date fails the check;
- every variable a committed `.env.example` documents appears in the inventory.

A copied `assets/credentials.example.yaml` fails until every field is answered: a scaffold is not a
record, the same way a `<placeholder>` task is not a check.

It does not check scope sufficiency, and it never looks for a value. Absent inventory is `skipped`,
never a failure: a project with no credentials is not wrong.

## The rules a harness follows

These are what `scripts/ci_read.py` already does with a token, generalized:

- **Read the environment, never the repository.** A credential comes from the process environment or a
  secret store this machine already has. `.env` is not a file the harness loads.
- **Never print, log, store or pass it in argv.** `ps` shows arguments; logs outlive secrets.
- **No credential means no request.** Not a warning, not a degraded attempt — zero calls.
- **Never forward it to another host.** Redirects, artifact URLs and third-party APIs get no header.
- **Scrub before emitting.** Even a well-behaved error body can echo what it received.
- **Read with it, and stop there.** Rotation, provisioning and storage are the owner's acts. A harness
  that can rotate is a harness that can take a project down.

A credential that appears in a log or an issue is compromised: rotate it, then find the line that
printed it.

## Rotation

1. Create the new value at the same place the record names, with the same scopes.
2. Put it where consumers read it — environment, CI secret, secret store.
3. Run the recorded `verify` command. A failure here means the old value is still in use somewhere: find
   it before revoking the old one.
4. Revoke the old value, update `reviewed`, and commit the record change with the rest of the work.

The order matters. Revoking first turns a rotation into an outage with no way to tell which consumer
broke. Verifying first costs a few minutes and names the culprit.

## What this deliberately leaves out

Content-level scanning — entropy, known token prefixes, git history. The registry capability says so:
`credentials-managed` reaches `enforced` only when a task names a scanner (`gitleaks`,
`detect-secrets`, `trufflehog`, `sops`, or a command that reads the inventory), because a filename is
not evidence that the file was read. Bundling a scanner would make the skill own a dependency and its
updates; wiring one is the project's call, and the audit reports which of the two states it is in.
