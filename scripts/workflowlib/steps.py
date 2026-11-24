"""foundation stages: discover -> interview -> assess -> [apply -> validate].

Stateless: nothing saved; `done --stage S` names the finished stage and the orchestrator carries results.
Every check receives the run's root and reads that tree, whatever the working directory.
"""
import json
import subprocess
import sys
from pathlib import Path

from .registry import LADDER, MARKERS, REGISTRY

MODE = 'stateless'
ORDER = ['discover', 'interview', 'assess', 'apply', 'validate']

SCRIPTS = Path(__file__).resolve().parents[1]
DECISIONS = '.agents/foundation.json'
RECORD = 'decisions-record'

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


def check_assess(state, payload, root):
    _enum(payload, 'mode', ['audit', 'plan'])
    caps = payload.get('capabilities')
    if not isinstance(caps, dict):
        raise ValueError('`capabilities` must be an object keyed by capability id.')
    missing = [k for k in REGISTRY if k not in caps]
    if missing:
        raise ValueError(f'Classify every capability; missing: {", ".join(missing)}.')
    approved = payload.get('approved')
    if not isinstance(approved, list) or any(a not in REGISTRY and a != RECORD for a in approved):
        raise ValueError(f'`approved` must be a list of capability ids or `{RECORD}`.')
    if payload['mode'] == 'audit' and set(approved) - {RECORD}:
        raise ValueError(f'Audit mode writes only the record; `approved` may hold only `{RECORD}`.')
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
    if not isinstance(payload.get('run', []), list):
        raise ValueError('`run` must be a list of approved commands.')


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
    base = Path(root).resolve()
    outside = [c for c in changed if base != Path(base, c).resolve() and base not in Path(base, c).resolve().parents]
    if outside:
        raise ValueError(f'`changed` paths outside the project root: {", ".join(map(str, outside))}.')


def check_validate(state, payload, root):
    for key in ('changed', 'passed', 'remaining'):
        if not isinstance(payload.get(key), list):
            raise ValueError(f'`{key}` must be a list.')
    outcome = payload.get('outcome')
    if outcome not in ('complete', 'failed'):
        raise ValueError('`outcome` must be `complete` or `failed`.')
    _, result = _run('validate.py', root)
    failed = result.get('failed') or []
    if failed and outcome == 'complete':
        raise ValueError(f'validate.py reports failures ({", ".join(failed)}); `outcome` must be `failed`.')


CHECKS = {'discover': check_discover, 'interview': check_interview, 'assess': check_assess,
          'apply': check_apply, 'validate': check_validate}


def advance(state, payload):
    """Return the next stage, or None to finish. Assess ends the run unless the user approved items."""
    phase = state['phase']
    if phase == 'assess':
        return 'apply' if payload['approved'] else None
    if phase == 'validate':
        return None
    return ORDER[ORDER.index(phase) + 1]
