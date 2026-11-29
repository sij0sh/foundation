"""The gate probe: an external binary behind a subprocess contract, found on PATH, never installed.

The workflow still works with no gate installed: the guard stage computes its own precondition and reads
the verdict it is handed, and only the flags coupling and the renderers below reach for this module. It
reads the repo's optional `guard` block for the pin, probes the binary by running `gate --help` (the
reference implementation has no version flag) and builds argv lists before executing them. Rendering is
plain text and deterministic, because no YAML library is allowed here. No printing, no repository named.
Python 3.9+, standard library only.
"""
import importlib.metadata
import json
import shlex
import shutil
import subprocess
from pathlib import Path

TOOL = 'ci-guard'  # the default binary name; any implementation of the contract is a drop-in
RECORD = '.agents/foundation.json'
PROBE_TIMEOUT = 10.0
GATE_TIMEOUT = 300.0
FLAGS = 'flags.json'
LEDGER = '.harness/invariants.yaml'
ARTIFACT = '.agents/artifacts/guard/gate.json'
TASK_MANIFEST = '.agents/artifacts/guard/task.json'
# Files the gate protects from the change that repairs a failure: a worker must never disarm the
# check that caught it. Rendered into the task manifest, in two groups because the gate reads two.
SUITE_GLOBS = (
    'tests/**',
    'test/**',
    '**/test_*.py',
    '**/*_test.py',
    'conftest.py',
)
RUNNER_GLOBS = ('pyproject.toml', 'package.json', '.github/workflows/*.yml')
PROTECTED_GLOBS = SUITE_GLOBS + RUNNER_GLOBS
TEST_DIRS = ('tests', 'test', '__tests__')
TEST_SUFFIXES = ('.test.js', '.test.ts', '.spec.js', '.spec.ts', '.test.jsx', '.test.tsx')


def _text(value):
    """A non-empty stripped string, else None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def config(root):
    """The repo's optional `guard` block as `{pin, source, strict, error}`.

    Tolerant by design: an absent record, an absent block or absent keys are valid and yield
    `None`, `None`, `False` and no error. Malformed JSON, an unreadable file or a wrong type
    yields those defaults plus a short error token, and never raises.
    """
    base = {'pin': None, 'source': None, 'strict': False, 'error': None}
    try:
        text = (Path(root) / RECORD).read_text(encoding='utf-8')
    except FileNotFoundError:
        return base
    except (OSError, UnicodeDecodeError):
        return dict(base, error='unreadable-record')
    try:
        data = json.loads(text)
    except ValueError:
        return dict(base, error='malformed-record')
    if not isinstance(data, dict):
        return dict(base, error='malformed-record')
    block = data.get('guard')
    if block is None:
        return base
    if not isinstance(block, dict):
        return dict(base, error='malformed-guard')
    pin, source, strict = block.get('pin'), block.get('source'), block.get('strict', False)
    wrong = ((pin is not None and not isinstance(pin, str))
             or (source is not None and not isinstance(source, str))
             or not isinstance(strict, bool))
    if wrong:
        return dict(base, error='malformed-guard')
    return {'pin': _text(pin), 'source': _text(source), 'strict': strict, 'error': None}


def _dist_version():
    """The installed distribution's version, or None.

    Best effort: the binary has no version flag, so a present binary whose version cannot be read
    stays available with `version: None` instead of reading as a mismatch.
    """
    try:
        return importlib.metadata.version(TOOL)
    except (importlib.metadata.PackageNotFoundError, ValueError, OSError):
        return None


def _same_version(pin, version):
    """True or False when both sides are readable, else None: an unknown version is not a mismatch."""
    left, right = _text(pin), _text(version)
    if left is None or right is None:
        return None
    return left.lstrip('vV') == right.lstrip('vV')


def probe(root):
    """Locate the gate and prove it runs: `{available, path, version, pin, match, error}`.

    `shutil.which`, then `[path, 'gate', '--help']` with a list argv, no shell and a timeout. Never
    raises: absent, nonzero, OSError and timeout are `available: False` with a short error token
    ('not-found', 'probe-failed', 'probe-timeout'). `match` is None when either side is unknown.
    """
    settings = config(root)
    path = shutil.which(TOOL)
    version = _dist_version()
    result = {'available': False, 'path': path, 'version': version, 'pin': settings['pin'],
              'match': None, 'error': 'not-found'}
    if path is None:
        return result
    try:
        help_run = subprocess.run([path, 'gate', '--help'], capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=PROBE_TIMEOUT, shell=False)
    except subprocess.TimeoutExpired:
        return dict(result, error='probe-timeout')
    except OSError:
        return dict(result, error='probe-failed')
    if help_run.returncode != 0:
        return dict(result, error='probe-failed')
    return {'available': True, 'path': path, 'version': version, 'pin': settings['pin'],
            'match': _same_version(settings['pin'], version), 'error': None}


def available(root):
    """Whether a gate can run for this root. Unavailable is never a pass."""
    return probe(root)['available']


def gate_argv(base, head, path=None):
    """argv for one gate run over `base..head`. Built here, never run here.

    `--base` and `--head` are the reference implementation's documented flags; the optional report
    flags are confirmed against the installed binary in Phase 4, so nothing extra is invented now.
    """
    return [path or TOOL, 'gate', '--base', str(base), '--head', str(head)]


def check_flags_argv(flags_path, path=None):
    """argv for the flags check. The gate reads the file; this module never rewrites it."""
    return [path or TOOL, 'check-flags', str(flags_path)]


def _quote(value):
    """One ledger scalar, quoted for the gate's YAML subset.

    That parser strips a matching pair of outer quotes and unescapes nothing, so a backslash escape would
    survive as two characters. Single quotes are therefore chosen when the text holds a double quote, and a
    text holding both has its double quotes normalised; the value is flattened to one line either way.
    """
    text = ' '.join(str(value).split())
    if '"' in text and "'" in text:
        text = text.replace('"', "'")
    mark = "'" if '"' in text else '"'
    return mark + text + mark


def _test_path(path):
    """Whether one path is a test file: inside a test directory, or named like a test."""
    parts = Path(str(path)).parts
    name = parts[-1] if parts else ''
    if any(part in TEST_DIRS for part in parts[:-1]):
        return True
    return name.startswith('test_') or name.endswith(('_test.py',) + TEST_SUFFIXES)


def _rows(plan):
    """`[(invariant id, plan item)]` in plan order, first item winning, ids sorted inside an item."""
    seen, rows = set(), []
    for item in plan if isinstance(plan, list) else []:
        if not isinstance(item, dict):
            continue
        for invariant in sorted(str(one) for one in item.get('invariants') or []):
            if invariant not in seen:
                seen.add(invariant)
                rows.append((invariant, item))
    return rows


def _row_text(invariant, item):
    """One advisory ledger row: a new invariant is proposed, never required, until a human edits it."""
    files = [_quote(one) for one in item.get('files') or []]
    return [
        '  - id: ' + _quote(invariant),
        '    status: proposed',
        '    severity: standard',
        '    enforcement: advisory',
        '    verification: unit',
        '    statement: ' + _quote(item.get('outcome') or 'Statement pending.'),
        '    rationale: ' + _quote('Derived from approved plan item %s.' % (item.get('id') or 'unnamed')),
        '    code_paths: [' + ', '.join(files) + ']',
    ]


def _ledger_ids(text):
    """Invariant ids already in a ledger, read as lines: this module never parses YAML."""
    ids = set()
    for line in (text or '').splitlines():
        stripped = line.strip()
        if stripped.startswith('- id:'):
            ids.add(stripped[len('- id:'):].strip().strip('"\''))
    return ids


def render_invariants(plan, current=None):
    """The `.harness/invariants.yaml` text for `plan`, given the ledger already in the repo.

    `current` is that file's text, or None when the repo has no ledger. An existing id keeps its row
    exactly as written -- the renderer only appends what the plan adds, and never rewrites a human's
    status, severity or enforcement. Nothing renders `required`: a generated row is advisory until a
    test covers it and someone promotes it.
    """
    rows = _rows(plan)
    if current is None:
        lines = ['version: 1', 'invariants:']
        for invariant, item in rows:
            lines.extend(_row_text(invariant, item))
        return '\n'.join(lines) + '\n'
    text = current.rstrip('\n')
    kept = _ledger_ids(text)
    added = [(invariant, item) for invariant, item in rows if invariant not in kept]
    if not added:
        return text + '\n'
    tail = [line for line in text.splitlines() if line.strip()]
    if tail and not tail[-1].startswith((' ', '\t')) and tail[-1].strip() != 'invariants:':
        raise ValueError('the existing ledger ends outside its `invariants:` list; append the rows by hand.')
    for invariant, item in added:
        text += '\n' + '\n'.join(_row_text(invariant, item))
    return text + '\n'


def render_task_manifest(item):
    """The gate's task manifest for one plan item, in the keys its loader reads.

    The defaults are the strict ones on purpose: type `feature` and `allow_test_edit: false` mean a plan
    item that touches a protected test file is a violation, so a repair cannot edit the suite that caught
    it. A test-only item opts in explicitly. `test_command` is the string the gate splits with shlex.
    """
    files = [str(one) for one in (item or {}).get('files') or []]
    check = (item or {}).get('check')
    command = ' '.join(shlex.quote(str(one)) for one in check) if check else None
    return {
        'type': 'feature',
        'allow_test_edit': bool(files) and all(_test_path(one) for one in files),
        'test_command': command,
        'protected_globs': list(SUITE_GLOBS),
        'runner_config_globs': list(RUNNER_GLOBS),
    }


def _run_gate(run_argv, root):
    """One invocation: `(exit code, verdict or None, whether the process ran at all)`."""
    try:
        run = subprocess.run(run_argv, cwd=str(root), capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=GATE_TIMEOUT, shell=False)
    except (OSError, subprocess.SubprocessError):
        return 2, None, False
    try:
        verdict = json.loads(run.stdout)
    except ValueError:
        verdict = None
    return run.returncode, (verdict if isinstance(verdict, dict) else None), True


def gate(root, base, head, argv=None):
    """Run the gate over `base..head` and return `(exit_code, verdict or None)`.

    `gate_argv` carries no `--repo`, so this runs with `cwd=root` and that is what selects the repository.
    A non-zero exit that still prints a verdict is a verdict, not a tool error. Exit 2 without one is
    neither a pass nor a failure: it gets exactly one retry with the identical argv, and a second 2 is an
    error the run reports. A timeout, a missing binary or unparseable stdout is `(2, None)`, which reads as
    an error, never as a pass.
    """
    run_argv = list(argv) if argv is not None else gate_argv(base, head)
    code, verdict, ran = _run_gate(run_argv, root)
    if ran and code == 2 and verdict is None:
        code, verdict, ran = _run_gate(run_argv, root)
    return (code, verdict) if verdict is not None else (2, None)


def check_flags(root, flags_path=FLAGS):
    """Run the gate's flags check and return `(exit_code, payload or None)`.

    0 means every flag has an owner and an unexpired TTL, 1 means the registry is expired or incomplete
    and the run ends as a migration, 2 means the file is unreadable and the run is blocked. The payload is
    the check's JSON when it prints any, else its bounded text.
    """
    path = Path(str(flags_path))
    argv = check_flags_argv(path if path.is_absolute() else Path(str(root)) / path)
    try:
        run = subprocess.run(argv, cwd=str(root), capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=PROBE_TIMEOUT, shell=False)
    except (OSError, subprocess.SubprocessError):
        return 2, None
    try:
        payload = json.loads(run.stdout)
    except ValueError:
        payload = {'stdout': run.stdout[-2000:], 'stderr': run.stderr[-2000:]}
    return run.returncode, payload


def decision(verdict):
    """Route one verdict: `accept`, `repair`, `escalate` or `blocked`.

    The routes come from the gate, so this reads them and never recomputes a rule: tampering and the two
    human-owned routes escalate, a repairable violation is one repair round, and only a clean pass accepts.
    """
    routes = {one.get('route') for one in (verdict or {}).get('violations') or [] if isinstance(one, dict)}
    if 'escalate_tampering' in routes or routes & {'prune_or_migrate', 'review_mutants'}:
        return 'escalate'
    if (verdict or {}).get('status') == 'blocked':
        return 'blocked'
    if 'reject_to_worker' in routes:
        return 'repair'
    return 'accept' if (verdict or {}).get('status') == 'pass' else 'escalate'


def report(root, verdict):
    """Write one verdict and its derived decision to the artifact path, and return that path.

    The decision is written, never read back as evidence: it is recomputed from the verdict on every round.
    The artifact lives under `.agents/artifacts/`, which the skill's ignore file covers, so writing it keeps
    the tree clean and the next round's precondition honest.
    """
    path = Path(root) / ARTIFACT
    path.parent.mkdir(parents=True, exist_ok=True)
    body = dict(verdict or {}, schema='foundation.guard/1', decision=decision(verdict))
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return path
