"""foundation stages: discover -> interview -> assess -> [apply -> guard -> validate].

Stateless: nothing saved; `done --stage S` names the finished stage and the orchestrator carries results.
Every check receives the run's root and reads that tree, whatever the working directory.
"""
import fnmatch
import json
import subprocess
import sys
from pathlib import Path

from . import guard
from .registry import LADDER, MARKERS, REGISTRY

MODE = 'stateless'
ORDER = ['discover', 'interview', 'assess', 'apply', 'guard', 'validate']
# The linear edges come from ORDER alone, so a stage added later cannot drift out of the graph: only the
# two stages whose edge depends on the payload (assess, guard) are routed by name in `advance`.
NEXT = {stage: (ORDER[index + 1] if index + 1 < len(ORDER) else None) for index, stage in enumerate(ORDER)}

SCRIPTS = Path(__file__).resolve().parents[1]
DECISIONS = '.agents/foundation.json'
RECORD = 'decisions-record'
# Capability ids added after 0.0.8 that a payload written against 0.0.8 may omit: the audit still
# derives their level. One minor version of back-fill only, removed at 0.2.0.
BACKFILL_IDS = ('guardrails',)

PROMPTS = {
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
        'reports, keep its level, set `n/a` where it does not apply and list that id in `approved`, and give the '
        'evidence behind either — the audit\'s level is the floor, and the smallest fix that closes a gap is worth '
        'more than a better tool. Answer its own question: which foreseeable failure is not prevented, detected or '
        'recoverable. Order gaps by the failure each leaves open and what closing it costs, using the project\'s '
        'existing tooling and ecosystem-native checks before anything the skill would add. Then ask the user which '
        f'items to apply, whether to record the decisions (`{RECORD}`, writes only `{DECISIONS}`), and which of '
        'their commands `validate` may run. Send `{"mode": "audit|plan", "capabilities": {"<id>": {"level": "...", '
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
    'guard': (
        'Run the guardrail gate over the committed range `base..head` and read its JSON verdict: it diffs commits, '
        'so an uncommitted edit is invisible to it and the tree must be clean before it runs. Report `status`, '
        '`reason`, `exit_code`, each violation with its `route` and `file`, and the `gaps`. A `reject_to_worker` '
        'violation is one repair round back in `apply` while `round` is below `attempt_cap`; an `escalate_tampering` '
        'route ends the run where it stands, because a repair must never disarm the check that caught it. Send '
        '{\"round\": 0, \"attempt_cap\": 3, \"base\": \"<sha>\", \"head\": \"<sha>\", \"status\": '
        '\"pass|fail|unavailable|error|blocked\", \"reason\": null, \"exit_code\": 0, \"violations\": [{\"rule_id\": '
        '\"...\", \"route\": \"...\", \"file\": \"...\"}], \"history\": [[\"<rule_id>\", ...]], \"flags\": {}, '
        '\"gaps\": []} with the round you are reporting.'
    ),
    'validate': (
        'Run `scripts/validate.py --root .`, only the commands the user approved in assess, and review `git diff`. '
        'Answer its own question: what evidence is missing that could invalidate the claim of completion. Report '
        'each claim with its evidence and every check that failed, was skipped or could not run; a run that ends '
        'with failures is `failed`, not complete. Send `{"changed": [...], "passed": [...], "remaining": [...], '
        '"outcome": "complete|failed"}`.'
    ),
}

DONE_MSG = 'DONE: report the outcomes and their evidence, then stop for review.'


def _enum(payload, key, allowed):
    if payload.get(key) not in allowed:
        raise ValueError(f'`{key}` must be one of: {", ".join(allowed)}.')


def _run(script, root):
    out = subprocess.run([sys.executable, str(SCRIPTS / script), '--root', str(root)],
                         capture_output=True, text=True)
    try:
        return out.returncode, json.loads(out.stdout)
    except json.JSONDecodeError:
        raise ValueError(f'{script} did not print JSON: {out.stderr.strip() or out.stdout[:200]}') from None


def _audit(root):
    code, report = _run('audit.py', root)
    if code != 0:
        raise ValueError(f'audit.py failed for {root}: {report.get("error", "no report")}')
    return report


def _outside(root, paths):
    """Paths that resolve outside `root`: the containment test every written path passes."""
    base = Path(root).resolve()
    return [p for p in paths if base != Path(base, p).resolve() and base not in Path(base, p).resolve().parents]


def check_discover(state, payload, root):
    report = _audit(root)
    if report.get('root') != str(Path(root).resolve()):
        raise ValueError(f'audit.py reported root {report.get("root")!r}, not the run root {str(root)!r}.')
    _enum(payload, 'kind', ['greenfield', 'brownfield'])
    _enum(payload, 'maturity', ['prototype', 'mvp', 'production'])
    _enum(payload, 'mode', ['audit', 'plan'])


def check_interview(state, payload, root):
    n = payload.get('questions_asked')
    if not isinstance(n, int) or not 0 <= n <= 5:
        raise ValueError('`questions_asked` must be an integer from 0 to 5.')
    if not isinstance(payload.get('decisions'), dict):
        raise ValueError('`decisions` must be an object.')


ITEM_KEYS = ('id', 'capability', 'outcome', 'files', 'invariants', 'check', 'evidence')
AUTONOMY_LEVELS = ('supervised', 'unattended')
KEBAB_CHARS = set('abcdefghijklmnopqrstuvwxyz0123456789')
INVARIANT_CHARS = set('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-')
# Tokens a bounded commit may never hold: they rewrite published history, skip a hook or leave the machine.
VERBOTEN = ('--amend', '--no-verify', 'push')


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _kebab(value):
    return _text(value) and all(part and set(part) <= KEBAB_CHARS for part in value.split('-'))


def _invariant(value):
    return (_text(value) and value.startswith('INV-') and bool(value[4:])
            and set(value[4:]) <= INVARIANT_CHARS)


def _argv(value):
    return isinstance(value, list) and bool(value) and all(_text(token) for token in value)


def _verboten(argv):
    """The token a bounded commit may not hold; `-a` counts only as its own token."""
    for token in argv:
        if token == '-a' or any(bad in token for bad in VERBOTEN):
            return token
    return None


def _covered(path, glob):
    """`glob` covers `path`: `**` spans directories, `*` and `?` stay inside one name."""
    names, pattern = path.split('/'), glob.rstrip('/').split('/')

    def walk(name, step):
        if step == len(pattern):
            return name == len(names)
        if pattern[step] == '**':
            return any(walk(k, step + 1) for k in range(name, len(names) + 1))
        return (name < len(names) and fnmatch.fnmatchcase(names[name], pattern[step])
                and walk(name + 1, step + 1))

    return walk(0, 0)


def _approves(entry, argv):
    """A `run` entry approves a command as the argv list itself or as the words it spells."""
    return entry == argv or entry == ' '.join(argv)


def _anchored(glob, files):
    """The glob's literal leading directory is one a plan item already writes in."""
    literal = []
    for part in glob.rstrip('/').split('/'):
        if any(char in part for char in '*?['):
            break
        literal.append(part)
    prefix = '/'.join(literal)
    return bool(prefix) and any(f == prefix or f.startswith(prefix + '/') for f in files)


def _plan_items(payload, approved, root):
    """The approved plan items, each naming one change, its bounds and the check that proves it."""
    plan = payload.get('plan')
    if plan is None:
        return []
    if not isinstance(plan, dict):
        raise ValueError('`plan` must be an object with `items`.')
    items = plan.get('items')
    if not isinstance(items, list):
        raise ValueError('`plan` `items` must be a list of plan items.')
    seen = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('`plan` items must be objects.')
        key = item.get('id')
        if not _kebab(key):
            raise ValueError('`plan` item `id` must be a non-empty kebab-case string.')
        if key in seen:
            raise ValueError(f'`plan` item `{key}` appears twice; ids are unique.')
        seen.append(key)
        short = [k for k in ITEM_KEYS if k not in item]
        if short:
            raise ValueError(f'`plan` item `{key}` is missing: {", ".join(short)}.')
        extra = [k for k in item if k not in ITEM_KEYS]
        if extra:
            raise ValueError(f'`plan` item `{key}` has unknown keys: {", ".join(extra)}.')
        capability = item['capability']
        if capability not in REGISTRY:
            raise ValueError(f'`plan` item `{key}` `capability` is not a registry id: {capability}.')
        if capability not in approved:
            raise ValueError(f'`plan` item `{key}` needs `{capability}` in `approved`; '
                             'the user did not approve it.')
        if not _text(item['outcome']):
            raise ValueError(f'`plan` item `{key}` needs a non-empty `outcome`.')
        files = item['files']
        if not isinstance(files, list) or not files or not all(_text(f) for f in files):
            raise ValueError(f'`plan` item `{key}` `files` must be a non-empty list of repo-relative paths.')
        outside = _outside(root, files)
        if outside:
            raise ValueError(f'`plan` item `{key}` `files` outside the project root: {", ".join(outside)}.')
        invariants = item['invariants']
        if not isinstance(invariants, list) or not all(_invariant(v) for v in invariants):
            raise ValueError(f'`plan` item `{key}` `invariants` must be `INV-` ids of A-Z, 0-9 and dashes.')
        if item['check'] is not None and not _argv(item['check']):
            raise ValueError(f'`plan` item `{key}` `check` must be an argv list of non-empty strings, or null.')
        evidence = item['evidence']
        if not isinstance(evidence, list) or not all(_text(e) for e in evidence):
            raise ValueError(f'`plan` item `{key}` `evidence` must be a list of repo-relative paths.')
        outside = _outside(root, evidence)
        if outside:
            raise ValueError(f'`plan` item `{key}` `evidence` outside the project root: {", ".join(outside)}.')
    return items


def _autonomy(payload, run, items, root):
    """The autonomy contract, bounded by what the same approval covers: no write or spawn outside it."""
    block = payload.get('autonomy')
    if block is None:
        return
    if not isinstance(block, dict):
        raise ValueError('`autonomy` must be an object.')
    level = block.get('level', 'supervised')
    if level not in AUTONOMY_LEVELS:
        raise ValueError(f'`autonomy` `level` must be one of: {", ".join(AUTONOMY_LEVELS)}.')
    approver = block.get('approver', '')
    if not isinstance(approver, str):
        raise ValueError('`autonomy` `approver` must be a string.')
    if level == 'unattended' and not approver.strip():
        raise ValueError('`autonomy` `unattended` needs a non-empty `approver`.')
    cap = block.get('attempt_cap', 3)
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 5:
        raise ValueError('`autonomy` `attempt_cap` must be an integer from 1 to 5.')
    commit = block.get('commit', {})
    if not isinstance(commit, dict):
        raise ValueError('`autonomy` `commit` must be an object.')
    allowed = commit.get('allowed', False)
    if not isinstance(allowed, bool):
        raise ValueError('`autonomy` `commit` `allowed` must be true or false.')
    prefix = commit.get('message_prefix', '')
    if not isinstance(prefix, str):
        raise ValueError('`autonomy` `commit` `message_prefix` must be a string.')
    write_allow = block.get('write_allow', [])
    if not isinstance(write_allow, list) or not all(_text(g) for g in write_allow):
        raise ValueError('`autonomy` `write_allow` must be a list of repo-relative globs.')
    outside = _outside(root, write_allow)
    if outside:
        raise ValueError(f'`autonomy` `write_allow` outside the project root: {", ".join(outside)}.')
    files = [f for item in items for f in item['files']]
    uncovered = [f for f in files if not any(_covered(f, g) for g in write_allow)]
    if uncovered:
        raise ValueError(f'`autonomy` `write_allow` does not cover plan `files`: {", ".join(uncovered)}.')
    # The record is approved by id (`RECORD`) and written at `DECISIONS`: both spellings may stand
    # beyond the plan files, and nothing else may.
    extra = [g for g in write_allow if g.rstrip('/') not in (RECORD, DECISIONS)
             and not any(_covered(f, g) for f in files)]
    if extra:
        raise ValueError(f'`autonomy` `write_allow` may add only the record: {", ".join(extra)}.')
    # A glob starting at the root (`**`, `*`) covers every plan file and so passes the check above
    # while unlocking the whole tree; every glob must name a directory a plan item writes in.
    loose = [g for g in write_allow if g.rstrip('/') not in (RECORD, DECISIONS)
             and not _anchored(g, files)]
    if loose:
        raise ValueError(f'`autonomy` `write_allow` glob is unanchored, so it unlocks paths the plan '
                         f'never names: {", ".join(loose)}.')
    commands = block.get('command_allow', [])
    if not isinstance(commands, list):
        raise ValueError('`autonomy` `command_allow` must be a list of argv lists.')
    for argv in commands:
        if not _argv(argv):
            raise ValueError('`autonomy` `command_allow` entries must be argv lists of non-empty strings.')
        bad = _verboten(argv)
        if bad:
            raise ValueError(f'`autonomy` `command_allow` entry holds `{bad}`; commits stay local and '
                             'never skip a hook.')
        if not any(_approves(entry, argv) for entry in run):
            raise ValueError(f'`autonomy` `command_allow` entry not in `run`: {" ".join(argv)}.')
    if allowed:
        if not prefix.strip():
            raise ValueError('`autonomy` `commit` `allowed` needs a non-empty `message_prefix`.')
        if not any(argv[:3] == ['git', 'add', '--'] and len(argv) > 3 for argv in commands):
            raise ValueError('`autonomy` `commit` `allowed` needs a `["git", "add", "--", ...]` entry '
                             'in `command_allow`.')
        if not any(argv[:3] == ['git', 'commit', '-m'] and len(argv) > 3 for argv in commands):
            raise ValueError('`autonomy` `commit` `allowed` needs a `["git", "commit", "-m", ...]` '
                             'entry in `command_allow`.')


def check_assess(state, payload, root):
    _enum(payload, 'mode', ['audit', 'plan'])
    caps = payload.get('capabilities')
    if not isinstance(caps, dict):
        raise ValueError('`capabilities` must be an object keyed by capability id.')
    missing = [k for k in REGISTRY if k not in caps and k not in BACKFILL_IDS]
    if missing:
        raise ValueError(f'Classify every capability; missing: {", ".join(missing)}.')
    approved = payload.get('approved')
    if not isinstance(approved, list) or any(a not in REGISTRY and a != RECORD for a in approved):
        raise ValueError(f'`approved` must be a list of capability ids or `{RECORD}`.')
    if payload['mode'] == 'audit':
        if set(approved) - {RECORD}:
            raise ValueError(f'Audit mode writes only the record; `approved` may hold only `{RECORD}`.')
        for key in ('plan', 'autonomy'):
            if payload.get(key) is not None:
                raise ValueError(f'`{key}` is only legal in plan mode; audit mode writes only the record.')
    derived = {k: v['level'] for k, v in _audit(root)['capabilities'].items()}
    for key, claim in caps.items():
        if not isinstance(claim, dict) or not str(claim.get('evidence', '')).strip():
            raise ValueError(f'`{key}` needs a level and evidence.')
        level = claim.get('level')
        if level not in LADDER and level not in MARKERS:
            raise ValueError(f'`{key}` needs a level from {", ".join(LADDER + MARKERS)}.')
        if level == 'n/a':
            if key not in approved:
                raise ValueError(f'`{key}` is `n/a` but the user did not approve it.')
        elif level == 'unavailable':
            if derived.get(key) != 'unavailable':
                raise ValueError(f'`{key}` is only `unavailable` where the audit says so.')
        elif derived.get(key) not in LADDER:
            raise ValueError(f'`{key}` keeps the audit level; the audit does not judge it.')
        elif LADDER.index(level) > LADDER.index(derived[key]):
            raise ValueError(f'`{key}` claims `{level}`; the audit derives at most `{derived[key]}`.')
    run = payload.get('run', [])
    if not isinstance(run, list):
        raise ValueError('`run` must be a list of approved commands.')
    items = _plan_items(payload, approved, root)
    _autonomy(payload, run, items, root)


def check_apply(state, payload, root):
    path = Path(root) / DECISIONS
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f'{DECISIONS} must exist and be valid JSON: {error}') from None
    for key in ('kind', 'maturity', 'decisions', 'accepted', 'declined', 'updated'):
        if key not in record:
            raise ValueError(f'{DECISIONS} is missing `{key}`.')
    approved = payload.get('approved')
    if not isinstance(approved, list):
        raise ValueError('`approved` must be a list of the ids written.')
    unaccepted = [a for a in approved if a not in (record.get('accepted') or [])]
    if unaccepted:
        raise ValueError(f'`approved` ids missing from `accepted`: {", ".join(map(str, unaccepted))}.')
    changed = payload.get('changed')
    if not isinstance(changed, list) or not changed:
        raise ValueError('`changed` must list the files written.')
    outside = _outside(root, changed)
    if outside:
        raise ValueError(f'`changed` paths outside the project root: {", ".join(map(str, outside))}.')


GUARD_STATUSES = ('pass', 'fail', 'unavailable', 'error', 'blocked')
GUARD_EXIT_CODES = (0, 2, 3, None)
GUARD_ROUTES = ('reject_to_worker', 'prune_or_migrate', 'escalate_tampering', 'review_mutants')
# The two blockers `guard` computes itself: a dirty range may claim nothing else, and a verified clean
# range may not claim either of them.
BLOCKED_BY = ('dirty-tree', 'no-commit')
# Guard edges: an accepted range moves on, one repairable violation buys a repair round, and every other
# verdict ends the run. `guard.decision` owns that reading so the stage and the artifact cannot disagree.
GUARD_EDGES = {'accept': 'validate', 'repair': 'apply'}
GUARD_CAP = 3
# The gate's flags check names its own failure by exit code; each maps to the reason a blocked verdict owes.
FLAGS_REASONS = {1: 'flags-expired', 2: 'flags-invalid'}
GIT_STATUS = ['git', 'status', '--porcelain']
GIT_HEAD = ['git', 'rev-parse', 'HEAD']
GIT_TIMEOUT = 10
HEX_CHARS = set('0123456789abcdef')


def _git(root, argv):
    """One git argv's stdout, or None when git is missing, non-zero or the tree is not a repository."""
    try:
        out = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _hex(value):
    return _text(value) and set(value.lower()) <= HEX_CHARS


def _blocked_by(root, payload, head):
    """Why the gate cannot run here, computed from git and never read from the payload."""
    if head is None or str(payload.get('base') or '').lower() == head.lower():
        return 'no-commit'
    porcelain = _git(root, GIT_STATUS)
    return None if porcelain is not None and not porcelain.strip() else 'dirty-tree'


def _guard_edge(payload):
    """The guard stage's edge, read from the verdict: accept, one repair round, or end the run."""
    route = guard.decision(payload)
    rounds = payload.get('round')
    cap = payload.get('attempt_cap', GUARD_CAP)
    if route == 'repair' and isinstance(rounds, int) and rounds < cap:
        return GUARD_EDGES['repair']
    return GUARD_EDGES['accept'] if route == 'accept' else None


def _flags(root):
    """The gate's flags verdict for this tree: None when the repo keeps no registry."""
    if not (Path(root) / guard.FLAGS).is_file():
        return None
    code, _ = guard.check_flags(root, guard.FLAGS)
    return code


def _verdict(payload):
    """The verdict's shape and its own arithmetic: a payload that contradicts itself is an error."""
    _enum(payload, 'status', GUARD_STATUSES)
    status = payload['status']
    exit_code = payload.get('exit_code')
    if isinstance(exit_code, bool) or exit_code not in GUARD_EXIT_CODES:
        raise ValueError('`exit_code` must be 0, 2, 3 or null.')
    reason = payload.get('reason')
    if reason is not None and not isinstance(reason, str):
        raise ValueError('`reason` must be a string or null.')
    violations = payload.get('violations')
    if not isinstance(violations, list):
        raise ValueError('`violations` must be a list of objects.')
    for one in violations:
        if not isinstance(one, dict):
            raise ValueError('`violations` entries must be objects.')
        missing = [key for key in ('rule_id', 'route', 'file') if not _text(one.get(key))]
        if missing:
            raise ValueError(f'`violations` entry is missing: {", ".join(missing)}.')
        if one['route'] not in GUARD_ROUTES:
            raise ValueError(f'`route` must be one of: {", ".join(GUARD_ROUTES)}.')
    history = payload.get('history')
    if not isinstance(history, list) or not all(
            isinstance(entry, list) and all(_text(rule) for rule in entry) for entry in history):
        raise ValueError('`history` must be a list of rounds, each a list of rule ids.')
    if not isinstance(payload.get('flags'), dict):
        raise ValueError('`flags` must be an object.')
    gaps = payload.get('gaps')
    if not isinstance(gaps, list) or not all(isinstance(gap, str) for gap in gaps):
        raise ValueError('`gaps` must be a list of strings.')
    rounds = payload.get('round')
    if not isinstance(rounds, int) or isinstance(rounds, bool) or rounds < 0:
        raise ValueError('`round` must be an integer, 0 or more.')
    cap = payload.get('attempt_cap', GUARD_CAP)
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 5:
        raise ValueError('`attempt_cap` must be an integer from 1 to 5.')
    if rounds > cap:
        raise ValueError(f'`round` is {rounds}, beyond `attempt_cap` {cap}.')
    if len(history) != rounds:
        raise ValueError(f'`history` holds {len(history)} rounds; `round` is {rounds}.')
    if exit_code == 0 and (status != 'pass' or violations):
        raise ValueError('`exit_code` 0 means `status` `pass` and no `violations`.')
    if exit_code == 3 and not violations:
        raise ValueError('`exit_code` 3 means at least one violation.')
    if status == 'blocked' and not _text(reason):
        raise ValueError('`status` `blocked` needs a `reason`.')


def check_guard(state, payload, root):
    """Verify the run's precondition, then read the gate verdict the stage was handed.

    This check never runs the gate: it proves the range a gate would read exists -- a clean tree at a
    `HEAD` that differs from `base` -- and then reads a verdict that agrees with itself. The precondition
    is computed, not trusted: a dirty tree or an empty range accepts only `blocked`, and a claimed `pass`
    exits 1 rather than going green on a range nothing compared. A reported blocker ends the run; any
    other verdict is routed by `_guard_edge`.
    """
    head = _git(root, GIT_HEAD)
    head = head.strip() if head else None
    blocked, claimed = _blocked_by(root, payload, head), payload.get('reason')
    if blocked:
        if payload.get('status') != 'blocked' or claimed != blocked:
            raise ValueError(f'`status` must be `blocked` with `reason` `{blocked}`: the gate diffs a '
                             'committed range, so the tree must be clean and `base` behind `head`.')
        return None
    if payload.get('status') == 'blocked' and claimed in BLOCKED_BY:
        raise ValueError(f'`reason` is {claimed!r} but the tree is clean and `base` is behind `head`; '
                         'a precondition is computed here, not claimed.')
    base, given = payload.get('base'), payload.get('head')
    if not _hex(base):
        raise ValueError('`base` must be a hex commit hash: the range the gate diffed.')
    if not _hex(given):
        raise ValueError('`head` must be a hex commit hash: the commit the gate diffed.')
    if base.lower() == given.lower():
        raise ValueError('`base` and `head` must differ: an empty range proves nothing.')
    if given.lower() != head.lower():
        raise ValueError(f'`head` must equal `HEAD` ({head}), not {given}.')
    reason = FLAGS_REASONS.get(_flags(root))
    if reason:
        if payload.get('status') != 'blocked' or payload.get('reason') != reason:
            raise ValueError(f'`status` must be `blocked` with `reason` `{reason}`: the flags registry fails '
                             'the gate\'s own check, so this range cannot pass.')
        return None
    _verdict(payload)
    return _guard_edge(payload)


def check_validate(state, payload, root):
    for key in ('changed', 'passed', 'remaining'):
        if not isinstance(payload.get(key), list):
            raise ValueError(f'`{key}` must be a list.')
    outcome = payload.get('outcome')
    if outcome not in ('complete', 'failed'):
        raise ValueError('`outcome` must be `complete` or `failed`.')
    if outcome == 'complete':
        _accepted(root)
    _, result = _run('validate.py', root)
    failed = result.get('failed') or []
    if failed and outcome == 'complete':
        raise ValueError(f'validate.py reports failures ({", ".join(failed)}); `outcome` must be `failed`.')


def _accepted(root):
    """Complete needs the guard verdict for this range, and only an accept counts as evidence."""
    path = Path(root) / guard.ARTIFACT
    try:
        artifact = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ValueError(f'`{guard.ARTIFACT}` is missing: `complete` needs the guard verdict for this range.')
    except (OSError, ValueError):
        raise ValueError(f'`{guard.ARTIFACT}` is unreadable: write it from the guard stage\'s verdict.')
    if not isinstance(artifact, dict):
        raise ValueError(f'`{guard.ARTIFACT}` must hold one verdict object.')
    if artifact.get('decision') != 'accept' or artifact.get('exit_code') not in (0, None) or artifact.get('violations'):
        raise ValueError(f'`{guard.ARTIFACT}` is not an accept: `complete` needs a range the gate passed '
                         '(no violations, exit 0, decision accept).')


CHECKS = {'discover': check_discover, 'interview': check_interview, 'assess': check_assess,
          'apply': check_apply, 'guard': check_guard, 'validate': check_validate}


def advance(state, payload):
    """Return the next stage, or None to finish.

    Every stage follows `NEXT`; only assess and guard read the payload, because only their edge depends on
    it: assess ends the run unless the user approved items, and guard accepts, repairs once or ends the run.
    """
    phase = state['phase']
    if phase == 'assess':
        return 'apply' if payload['approved'] else None
    if phase == 'guard':
        return _guard_edge(payload)
    return NEXT[phase]
