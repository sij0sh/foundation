#!/usr/bin/env python3
"""Read-only checks on changed foundation files. Prints JSON {checks, failed}; exits 1 when any check fails.

Checks only files changed vs HEAD plus untracked files, so pre-existing problems do not mask new ones.
Parses config syntax and checks for committed secrets. Never executes project code.
Python 3.9+; TOML needs 3.11+ (else skipped); YAML needs PyYAML (else skipped).
"""
import argparse
import fnmatch
import json
import subprocess
import sys
from pathlib import Path

ENV_OK = ('.env.example', '.env.sample', '.env.template', '.envrc')
JSONC = ('tsconfig*.json', 'jsconfig*.json', '.vscode/*', 'devcontainer.json', '.devcontainer/*')


def git(root, *args):
    out = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-C', str(root), *args],
                         capture_output=True, text=True, timeout=30)
    return out.stdout.splitlines() if out.returncode == 0 else []


def parse_json(text):
    json.loads(text)


def parse_toml(text):
    import tomllib
    tomllib.loads(text)


def parse_yaml(text):
    import yaml
    list(yaml.safe_load_all(text))


PARSERS = [
    (('*.json',), parse_json, 'json'),
    (('*.toml',), parse_toml, 'tomllib (Python 3.11+)'),
    (('*.yml', '*.yaml'), parse_yaml, 'PyYAML'),
]


def plan_invariant_ids(root):
    """Invariant ids the approved plan claims, read from the decisions record.

    Read as text, not as a validated payload: this tool reports what the tree says and never rules on it.
    """
    try:
        data = json.loads((root / '.agents' / 'foundation.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    items = (data.get('plan') or {}).get('items') if isinstance(data, dict) else None
    return sorted({str(one) for item in items or [] if isinstance(item, dict)
                   for one in item.get('invariants') or []})


def ledger_ids(path):
    """`id:` values in the invariant ledger, read as lines so no YAML parser is needed here."""
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return {line.split(':', 1)[1].strip().strip('"\'') for line in lines
            if line.strip().startswith('id:') or line.strip().startswith('- id:')}


def artifact_problem(path):
    """Why a guard artifact contradicts itself, or None when it is consistent or absent.

    A decision is recomputed from a verdict every round, so an artifact that accepted a range while
    recording violations or a non-zero exit is stale or hand-edited: worth reporting, never worth trusting.
    """
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'unreadable JSON'
    if not isinstance(data, dict):
        return 'not one verdict object'
    if data.get('decision') != 'accept':
        return None
    if data.get('violations'):
        return 'accepts a range that records violations'
    if data.get('exit_code') not in (0, None):
        return 'accepts a range whose gate exited %s' % data.get('exit_code')
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.', help='project root')
    root = Path(parser.parse_args().root).resolve()
    checks = []

    def record(name, status, detail=''):
        checks.append({'name': name, 'status': status, 'detail': detail})

    try:
        changed = sorted(set(git(root, 'diff', '--name-only', 'HEAD') or git(root, 'diff', '--name-only', '--cached'))
                         | set(git(root, 'ls-files', '--others', '--exclude-standard')))
        tracked = git(root, 'ls-files')
    except (OSError, subprocess.TimeoutExpired):
        changed, tracked = [], []
        record('git', 'skipped', 'git unavailable')

    for name in changed:
        path = root / name
        if not path.is_file() or any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path.name, p) for p in JSONC):
            continue
        for patterns, parse, need in PARSERS:
            if not any(fnmatch.fnmatch(path.name, p) for p in patterns):
                continue
            try:
                parse(path.read_text(encoding='utf-8'))
                record(name, 'pass')
            except ImportError:
                record(name, 'skipped', f'needs {need}')
            except Exception as error:  # any read or parse error is a failure to report
                record(name, 'fail', (str(error).splitlines() or [''])[0][:200])
        if fnmatch.fnmatch(name, 'docs/adr/*.md') or fnmatch.fnmatch(name, 'docs/decisions/*.md'):
            try:
                ok = any(line.startswith('# ') for line in path.read_text(encoding='utf-8').splitlines()[:20])
            except (OSError, UnicodeDecodeError):
                ok = False
            record(f'{name} has a title', 'pass' if ok else 'fail')

    envs = [f for f in tracked + changed if Path(f).name.startswith('.env') and Path(f).name not in ENV_OK]
    record('no committed .env files', 'fail' if envs else 'pass', ', '.join(sorted(set(envs))))

    claims, ledger = plan_invariant_ids(root), ledger_ids(root / '.harness' / 'invariants.yaml')
    if not claims or ledger is None:
        record('plan invariants are in the ledger', 'skipped', 'no plan items or no ledger')
    else:
        missing = [one for one in claims if one not in ledger]
        record('plan invariants are in the ledger', 'fail' if missing else 'pass', ', '.join(missing))

    artifact = root / '.agents' / 'artifacts' / 'guard' / 'gate.json'
    problem = artifact_problem(artifact)
    if not artifact.is_file():
        record('guard artifact is consistent', 'skipped', 'not evidenced')
    else:
        record('guard artifact is consistent', 'fail' if problem else 'pass', problem or '')

    failed = [c['name'] for c in checks if c['status'] == 'fail']
    print(json.dumps({'changed': changed, 'checks': checks, 'failed': failed}, indent=2))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
