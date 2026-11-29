#!/usr/bin/env python3
"""Read-only project foundation scan. Prints JSON: root and git facts, tasks per runner, and each
registry capability's outcome, evidence, note and derived level.

Levels come from file and task text only. Never executes project code. Python 3.9+; standard library only.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from workflowlib.registry import BOUNDARY_WIRING, REGISTRY, SECRET_WIRING, TASK_CAPS, TASK_REQUIRED  # noqa: E402

SKIP = {'.git', 'node_modules', '.venv', 'venv', 'vendor', 'target', 'dist', 'build', '__pycache__', '.terraform'}
MANIFESTS = {
    'package.json': 'node', 'pyproject.toml': 'python', 'requirements.txt': 'python', 'go.mod': 'go',
    'Cargo.toml': 'rust', 'Gemfile': 'ruby', 'pom.xml': 'java', 'build.gradle': 'java', 'build.gradle.kts': 'java',
    'composer.json': 'php', 'mix.exs': 'elixir', 'deno.json': 'deno',
}
PACKAGING = ('package.json', 'pyproject.toml', 'go.mod', 'Cargo.toml', 'pom.xml')
LIMIT = 10
ENV_OK = ('.env.example', '.env.sample', '.env.template', '.envrc')
# A command that proves nothing: a shell no-op, text that admits it is not written yet, or an unresolved
# `<placeholder>` the operator has to fill in. A scaffold line is not evidence until someone edits it.
PLACEHOLDER = re.compile(r'^\s*(?::|true\b|echo\b)|TODO|placeholder|\bhere\b|<[^<>\s][^<>]*>', re.IGNORECASE)
RECIPE = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')
# Evidence that states what a project needs, beyond keeping files out of Git.
SECRETS_DOCUMENTED = ('.env.example', '.env.sample', '.sops.yaml', '.gitleaks.toml')


def first_line(text):
    lines = (text or '').strip().splitlines()
    return lines[0][:200] if lines else ''


def git(root, *args):
    """(ok, stdout, error) so a git failure never reads as an empty result."""
    try:
        out = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-C', str(root), *args],
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, '', first_line(str(error))
    if out.returncode != 0:
        return False, '', first_line(out.stderr) or f'git exited {out.returncode}'
    return True, out.stdout.strip(), None


def git_record(root):
    ok, _, error = git(root, 'rev-parse', '--git-dir')
    if not ok:
        return {'available': False, 'commits': None, 'dirty': None,
                'error': error or 'not a git repository'}
    commits_ok, commits, commits_error = git(root, 'rev-list', '--count', 'HEAD')
    dirty_ok, dirty, dirty_error = git(root, 'status', '--porcelain')
    return {'available': True,
            'commits': int(commits) if commits_ok and commits.isdigit() else None,
            'dirty': bool(dirty) if dirty_ok else None,
            'error': commits_error or dirty_error}


def walk(root):
    """Relative posix paths of files and dirs, pruning SKIP dirs before descending."""
    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        rel = Path(dirpath).relative_to(root)
        paths += [(rel / n).as_posix() for n in dirnames + filenames]
    return paths


def matches(paths, pattern):
    """Paths matching a glob; `**/x` also matches `x` at the root."""
    pats = [pattern, pattern[3:]] if pattern.startswith('**/') else [pattern]
    return [p for p in paths if any(fnmatch.fnmatch(p, q) for q in pats)][:LIMIT]


def tracked_env_files(root):
    found, listing, _ = git(root, 'ls-files')
    if not found:
        return []
    return [f for f in listing.splitlines()
            if Path(f).name.startswith('.env') and Path(f).name not in ENV_OK]


def read_lines(path):
    try:
        return path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []


def unquote(value):
    return value.strip().strip('"\'').strip()


def mise_tasks(path):
    """`[tasks.NAME]` blocks and their `run = "..."` line."""
    tasks, name = [], None
    for line in read_lines(path):
        text = line.strip()
        if text.startswith('[') and text.endswith(']'):
            name = unquote(text[len('[tasks.'):-1]) if text.startswith('[tasks.') else None
            continue
        if name and text.startswith('run') and '=' in text:
            tasks.append((name, unquote(text.split('=', 1)[1])))
    return tasks


def just_tasks(path):
    """`name:` recipes and their first body line."""
    lines = read_lines(path)
    tasks = []
    for index, line in enumerate(lines):
        if not line or line[0] in ' \t#[=' or line.startswith(('set ', 'export ', 'alias ', 'import ', 'mod ')):
            continue
        head = line.split(':', 1)[0]
        name = head.split()[0] if head.split() else ''
        if not RECIPE.match(name):
            continue
        command = ''
        for body in lines[index + 1:]:
            if not body.strip():
                continue
            if body[0] in ' \t' and not body.strip().startswith('#'):
                command = body.strip()
            break
        tasks.append((name, command))
    return tasks


def make_tasks(path):
    """`name:` targets and their first recipe line."""
    lines = read_lines(path)
    tasks = []
    for index, line in enumerate(lines):
        if not line or line[0] in ' \t#.' or ':' not in line or '=' in line.split(':', 1)[0]:
            continue
        command = ''
        for body in lines[index + 1:]:
            if not body.strip():
                break
            if body.startswith('\t'):
                command = body.strip()
            break
        for name in line.split(':', 1)[0].split():
            if RECIPE.match(name):
                tasks.append((name, command))
    return tasks


def npm_tasks(path):
    """`"scripts"` entries of package.json."""
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, ValueError):
        return []
    scripts = data.get('scripts') if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return []
    return [(name, str(command)) for name, command in scripts.items()]


RUNNERS = (
    ('mise', ('mise.toml', '.mise.toml'), mise_tasks),
    ('just', ('justfile', 'Justfile'), just_tasks),
    ('make', ('Makefile', 'makefile', 'GNUmakefile'), make_tasks),
    ('npm', ('package.json',), npm_tasks),
)


def is_placeholder(command):
    text = (command or '').strip()
    return not text or bool(PLACEHOLDER.search(text))


def read_tasks(root, required):
    """One block per runner file present, in precedence order; `missing` is what no runner declares."""
    blocks, declared = [], set()
    for runner, filenames, parse in RUNNERS:
        for filename in filenames:
            path = root / filename
            if not path.is_file():
                continue
            found = [{'name': name, 'command': command, 'placeholder': is_placeholder(command)}
                     for name, command in parse(path)]
            blocks.append({'runner': runner, 'found': found})
            declared.update(task['name'] for task in found)
            break
    missing = [name for name in required if name not in declared]
    for block in blocks:
        block['missing'] = missing
    return blocks, missing


def runs_task(cap, name, blocks, files):
    """A task named `name` that actually does the job: non-placeholder, and for a capability whose wiring
    is a specific tool, a command that names that tool or its config."""
    wiring = {'architecture-boundaries': names_boundary, 'credentials-managed': names_credentials}.get(cap)
    for block in blocks:
        for task in block['found']:
            if task['name'] != name or task['placeholder']:
                continue
            if wiring is None or wiring(task['command'], files):
                return True
    return False


def names_credentials(command, files):
    """A command that scans for secrets or reads the inventory: naming it is the only signal a scan can give."""
    text = (command or '').lower()
    if any(token in text for token in SECRET_WIRING):
        return True
    return any(Path(name).name.lower() in text for name in files)


def names_boundary(command, files):
    text = (command or '').lower()
    if any(token in text for token in BOUNDARY_WIRING):
        return True
    return any(Path(name).name.lower() in text for name in files)


def any_task(blocks):
    return any(block['found'] for block in blocks)


def latest_pin(root, files):
    for name in files:
        if Path(name).name not in ('mise.toml', '.mise.toml', '.tool-versions'):
            continue
        for line in read_lines(root / name):
            values = line.split('=', 1)[1:] if '=' in line else [line]
            if any(unquote(value).lower() == 'latest' for value in values):
                return True
    return False


def derive(cap, entry, root, files, blocks, tracked_env):
    """The level a capability reaches from file and task evidence alone, with a note naming the evidence."""
    if not entry['evidence']:
        return 'unavailable', 'no file signal; inspect the source'
    if cap == 'secrets-excluded' and tracked_env:
        return 'detected', f'tracked env file: {tracked_env[0]}'
    if cap == 'secrets-excluded' and files and not any(Path(n).name in SECRETS_DOCUMENTED for n in files):
        return 'detected', 'ignored env files are not a documented variable list'
    if cap == 'runtime-versions' and latest_pin(root, files):
        return 'detected', 'a tool version is pinned to latest'
    required = TASK_CAPS.get(cap)
    if required:
        real = [name for name in required if runs_task(cap, name, blocks, files)]
        if len(real) == len(required):
            if entry['enforced_by']:
                return 'enforced', f'tasks: {", ".join(required)}'
            return 'configured', f'task: {required[0]}'
        if files or any_task(blocks):
            return 'detected', f'missing or placeholder: {", ".join(n for n in required if n not in real)}'
        return 'none', 'no matching file or task'
    wired = [name for name in entry['enforced_by'] or () if runs_task(cap, name, blocks, files)]
    if files and wired:
        return 'enforced', f'evidence: {", ".join(files[:3])}; wired by: {", ".join(wired)}'
    if files:
        return 'configured', f'evidence: {", ".join(files[:3])}'
    if wired:
        return 'detected', f'wiring without declared config: {", ".join(wired)}'
    return 'none', 'no matching file or task'


def capabilities(root, paths, blocks, tracked_env):
    report = {}
    for cap, entry in REGISTRY.items():
        files = sorted({found for pattern in entry['evidence'] for found in matches(paths, pattern)})[:LIMIT]
        level, note = derive(cap, entry, root, files, blocks, tracked_env)
        report[cap] = {'outcome': entry['outcome'], 'level': level, 'evidence': files, 'note': note}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.', help='project root')
    root = Path(parser.parse_args().root).resolve()
    if not root.is_dir():
        print(json.dumps({'error': f'not a directory: {root}'}))
        return 1
    paths = walk(root)
    stacks = sorted({lang for name, lang in MANIFESTS.items() if matches(paths, f'**/{name}')})
    required = TASK_REQUIRED + (('build',) if any(matches(paths, f'**/{name}') for name in PACKAGING) else ())
    blocks, _ = read_tasks(root, required)
    tracked = tracked_env_files(root)
    report = {
        'root': str(root),
        'git': git_record(root),
        'warnings': [f'tracked env file: {f}' for f in tracked],
        'files': sum(1 for p in paths if (root / p).is_file()),
        'stacks': stacks,
        'decisions_record': (root / '.agents/foundation.json').is_file(),
        'tasks': blocks,
        'capabilities': capabilities(root, paths, blocks, tracked),
        'note': 'Levels are derived from file and task evidence only; read the files to judge present vs real. '
                'A placeholder command or a check nobody runs establishes nothing.',
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
