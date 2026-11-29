"""Tests for the read-only audit script."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'scripts' / 'audit.py'

MISE_ECHO = '''[tools]
python = "3.14"

[tasks.setup]
run = "echo 'install dependencies here'"

[tasks.test]
run = "echo 'run tests here'"

[tasks.lint]
run = "echo 'run linters here'"
'''

MISE_GUARD_SCAFFOLD = '''
[tasks.guard]
run = "<your-gate> gate --base \"${BASE:-origin/main}\" --head \"${HEAD:-HEAD}\""
'''

MISE_GUARD_WRITTEN = '''
[tasks.guard]
run = "guard-tool gate --base origin/main --head HEAD"
'''

MISE_REAL = '''[tasks.setup]
run = "npm ci"

[tasks.test]
run = "pytest -q"

[tasks.lint]
run = "ruff check ."
'''

MAKEFILE = '''.PHONY: setup test lint

setup:
\tbin/setup

test:
\tpytest -q

lint:
\truff check .
'''

JUSTFILE = '''set shell := ["bash", "-c"]

setup:
    ./setup.sh

test:
    pytest -q

lint:
    ruff check .
'''


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, check=True)


def write_guard_scaffold(root):
    """The two evidence files a repo gets from the skill's guard templates."""
    write(root, '.harness/invariants.yaml', (ROOT / 'assets/guard/invariants.yaml').read_text(encoding='utf-8'))
    write(root, 'flags.json', (ROOT / 'assets/guard/flags.json').read_text(encoding='utf-8'))


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def run_audit(root):
    return subprocess.run(
        [sys.executable, str(AUDIT), '--root', str(root)],
        capture_output=True, text=True, check=False,
    )


def audit(root):
    result = run_audit(root)
    return json.loads(result.stdout)


def tasks_by_runner(report):
    return {block['runner']: block for block in report['tasks']}


class AuditTests(unittest.TestCase):
    def test_reports_levels_stacks_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'mise.toml', '[tools]\npython = "3.14"\n')
            (root / 'tests').mkdir()
            write(root, 'package.json', '{}')
            write(root, '.gitignore', 'state/\n')

            result = run_audit(root)

            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['stacks'], ['node'])
            self.assertEqual(report['files'], 3)
            self.assertFalse(report['decisions_record'])
            self.assertEqual(report['warnings'], [])
            caps = report['capabilities']
            self.assertIn('mise.toml', caps['runtime-versions']['evidence'])
            self.assertEqual(caps['runtime-versions']['level'], 'configured')
            self.assertIn('tests', caps['tests-lint']['evidence'])
            self.assertEqual(caps['secrets-excluded']['level'], 'detected')
            self.assertEqual(tasks_by_runner(report)['mise']['missing'], ['setup', 'test', 'lint', 'build'])

    def test_non_repo_root_reports_git_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = audit(Path(tmp))

            self.assertFalse(report['git']['available'])
            self.assertIsNone(report['git']['commits'])
            self.assertIsNone(report['git']['dirty'])
            self.assertTrue(report['git']['error'])

    def test_placeholder_tasks_are_detected_not_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'mise.toml', MISE_ECHO)

            report = audit(root)

            found = {task['name']: task for task in tasks_by_runner(report)['mise']['found']}
            self.assertTrue(all(task['placeholder'] for task in found.values()))
            self.assertEqual(report['capabilities']['one-command-setup']['level'], 'detected')
            self.assertEqual(report['capabilities']['tests-lint']['level'], 'detected')
            self.assertIn('placeholder', report['capabilities']['one-command-setup']['note'])

    def test_an_unresolved_placeholder_task_does_not_read_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'mise.toml', MISE_REAL + MISE_GUARD_SCAFFOLD)
            write_guard_scaffold(root)

            report = audit(root)

            found = {task['name']: task for task in tasks_by_runner(report)['mise']['found']}
            self.assertTrue(found['guard']['placeholder'])
            self.assertEqual(report['capabilities']['guardrails']['level'], 'configured')

    def test_a_written_guard_task_reads_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'mise.toml', MISE_REAL + MISE_GUARD_WRITTEN)
            write_guard_scaffold(root)

            report = audit(root)

            found = {task['name']: task for task in tasks_by_runner(report)['mise']['found']}
            self.assertFalse(found['guard']['placeholder'])
            self.assertEqual(report['capabilities']['guardrails']['level'], 'enforced')

    def test_real_commands_are_configured_and_wired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'mise.toml', MISE_REAL)

            caps = audit(root)['capabilities']

            self.assertEqual(caps['one-command-setup']['level'], 'configured')
            self.assertEqual(caps['tests-lint']['level'], 'enforced')

    def test_named_boundary_wiring_is_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, '.importlinter', '[importlinter]\n')
            write(root, 'mise.toml', '[tasks.arch]\nrun = "lint-imports"\n')

            level = audit(root)['capabilities']['architecture-boundaries']['level']

            self.assertEqual(level, 'enforced')

    def test_generic_check_wires_no_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, '.importlinter', '[importlinter]\n')
            write(root, 'mise.toml', '[tasks.check]\nrun = "make check"\n')

            level = audit(root)['capabilities']['architecture-boundaries']['level']

            self.assertEqual(level, 'configured')

    def test_architecture_boundaries_derivations(self):
        cases = {
            'none': {},
            'detected': {'mise.toml': '[tasks.check]\nrun = "dependency-cruiser src"\n'},
            'configured': {'.importlinter': '[importlinter]\n'},
            'enforced': {'.importlinter': '[importlinter]\n',
                         'mise.toml': '[tasks.check]\nrun = "dependency-cruiser src"\n'},
        }
        for expected, files in cases.items():
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name, text in files.items():
                    write(root, name, text)

                self.assertEqual(audit(root)['capabilities']['architecture-boundaries']['level'], expected)

    def test_makefile_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'Makefile', MAKEFILE)

            report = audit(root)

            block = tasks_by_runner(report)['make']
            self.assertEqual({task['name'] for task in block['found']}, {'setup', 'test', 'lint'})
            self.assertEqual(block['missing'], [])
            self.assertEqual(report['capabilities']['one-command-setup']['level'], 'configured')

    def test_justfile_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'justfile', JUSTFILE)

            block = tasks_by_runner(audit(root))['just']

            self.assertEqual({task['name'] for task in block['found']}, {'setup', 'test', 'lint'})
            self.assertEqual(block['missing'], [])

    def test_two_runners_coexist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'justfile', 'test:\n    pytest -q\n\nlint:\n    ruff check .\n')
            write(root, 'Makefile', 'setup:\n\tbin/setup\n')

            report = audit(root)
            blocks = tasks_by_runner(report)

            self.assertEqual(set(blocks), {'just', 'make'})
            self.assertEqual(blocks['make']['missing'], [])
            self.assertEqual(report['capabilities']['one-command-setup']['level'], 'configured')

    def test_this_repo_declares_the_required_task_names(self):
        report = audit(ROOT)
        block = tasks_by_runner(report)['mise']

        self.assertEqual(block['missing'], [])
        self.assertLessEqual({'setup', 'test', 'lint'}, {task['name'] for task in block['found']})

    def test_credentials_managed_derivations(self):
        ledger = 'TOKEN:\n  purpose: x\n  owner: y\n  storage: env\n  scopes: none\n  verify: z\n'
        cases = {
            'none': ({}, 'none'),
            'inventory-only': ({'.agents/credentials.yaml': ledger}, 'configured'),
            'plain-check': ({'.agents/credentials.yaml': ledger,
                             'mise.toml': '[tasks.check]\nrun = "make check"\n'}, 'configured'),
            'scanner-task': ({'.agents/credentials.yaml': ledger,
                              'mise.toml': '[tasks.secrets]\nrun = "gitleaks detect"\n'}, 'enforced'),
            'inventory-read-by-check': ({'.agents/credentials.yaml': ledger,
                                         'mise.toml': '[tasks.check]\nrun = "python scripts/validate.py"\n'},
                                        'enforced'),
        }
        for case, (files, expected) in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name, text in files.items():
                    write(root, name, text)

                self.assertEqual(audit(root)['capabilities']['credentials-managed']['level'], expected)

    def test_a_placeholder_scanner_task_does_not_read_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, '.agents/credentials.yaml',
                  'TOKEN:\n  purpose: x\n  owner: y\n  storage: env\n  scopes: none\n  verify: z\n')
            write(root, 'mise.toml', '[tasks.secrets]\nrun = "echo gitleaks goes here"\n')

            self.assertEqual(audit(root)['capabilities']['credentials-managed']['level'], 'configured')

    def test_gitignore_alone_is_not_a_documented_variable_list(self):
        for with_template, expected in ((False, 'detected'), (True, 'configured')):
            with self.subTest(with_template=with_template), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write(root, '.gitignore', '.env\n')
                if with_template:
                    write(root, '.env.example', 'TOKEN=<your-token>\n')

                self.assertEqual(audit(root)['capabilities']['secrets-excluded']['level'], expected)

    @unittest.skipUnless(shutil.which('git'), 'git is required')
    def test_tracked_env_file_caps_secrets_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, 'init', '-q')
            write(root, '.gitignore', '.env\n')
            write(root, '.env', 'SECRET=1\n')
            git(root, 'add', '.gitignore')
            git(root, 'add', '-f', '.env')

            report = audit(root)

            self.assertEqual(report['warnings'], ['tracked env file: .env'])
            self.assertEqual(report['capabilities']['secrets-excluded']['level'], 'detected')

    @unittest.skipUnless(shutil.which('git'), 'git is required')
    def test_git_facts_are_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, 'init', '-q')
            git(root, 'config', 'user.email', 'test@example.com')
            git(root, 'config', 'user.name', 'Test')
            write(root, 'seed.txt', 'seed\n')
            git(root, 'add', 'seed.txt')
            git(root, 'commit', '-qm', 'seed')

            git_facts = audit(root)['git']

            self.assertEqual(git_facts, {'available': True, 'commits': 1, 'dirty': False, 'error': None})

    def test_logging_health_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            caps = audit(Path(tmp))['capabilities']

            self.assertEqual(caps['logging-health']['level'], 'unavailable')
            self.assertEqual(caps['logging-health']['evidence'], [])

    def test_missing_root_is_an_error(self):
        missing = Path(tempfile.gettempdir()) / 'foundation-test-does-not-exist'

        result = run_audit(missing)

        self.assertEqual(result.returncode, 1)
        self.assertIn('not a directory', json.loads(result.stdout)['error'])


if __name__ == '__main__':
    unittest.main()
