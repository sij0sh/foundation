"""The gate probe: an external binary behind a subprocess contract, found on PATH, never installed.

Inert for now: nothing imports this module, so the workflow keeps its five stages and every repo that
copies the skill works with no gate installed. It reads the repo's optional `guard` block for the pin,
probes the binary by running `gate --help` (the reference implementation has no version flag) and
builds argv lists without executing them. No printing, no writes, no repository named.
Python 3.9+, standard library only.
"""
import importlib.metadata
import json
import shutil
import subprocess
from pathlib import Path

TOOL = 'ci-guard'  # the default binary name; any implementation of the contract is a drop-in
RECORD = '.agents/foundation.json'
PROBE_TIMEOUT = 10.0
# Files the gate protects from the change that repairs a failure: a worker must never disarm the
# check that caught it. Rendered into the task manifest later; listed here so one module owns them.
PROTECTED_GLOBS = (
    'tests/**',
    'test/**',
    '**/test_*.py',
    '**/*_test.py',
    'conftest.py',
    'pyproject.toml',
    'package.json',
    '.github/workflows/*.yml',
)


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
