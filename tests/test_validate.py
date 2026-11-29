"""Tests for read-only validation of changed and untracked files."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALIDATE = ROOT / 'scripts' / 'validate.py'


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, check=True)


def init_repo(root):
    git(root, 'init', '-q')
    git(root, 'config', 'user.email', 'test@example.com')
    git(root, 'config', 'user.name', 'Test')
    (root / 'seed.txt').write_text('seed\n', encoding='utf-8')
    git(root, 'add', 'seed.txt')
    git(root, 'commit', '-qm', 'seed')


def run_validate(root):
    return subprocess.run(
        [sys.executable, str(VALIDATE), '--root', str(root)],
        capture_output=True, text=True, check=False,
    )


def plan_record(root, invariants):
    """A decisions record whose approved plan claims these invariants."""
    path = root / '.agents' / 'foundation.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'plan': {'items': [
        {'id': 'item', 'capability': 'tests', 'outcome': 'One behaviour.', 'files': ['src/a.py'],
         'invariants': list(invariants), 'check': None, 'evidence': []}]}}), encoding='utf-8')
    return path


def ledger(root, invariants):
    """A hand-written ledger, one advisory row per id."""
    path = root / '.harness' / 'invariants.yaml'
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ['version: 1', 'invariants:']
    for one in invariants:
        rows.extend(['  - id: "%s"' % one, '    status: active', '    enforcement: advisory'])
    path.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    return path


def artifact(root, **body):
    path = root / '.agents' / 'artifacts' / 'guard' / 'gate.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding='utf-8')
    return path


class ValidateTests(unittest.TestCase):
    def test_clean_repo_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)

            result = run_validate(root)

            self.assertEqual(result.returncode, 0, result.stdout)
            report = json.loads(result.stdout)
            self.assertEqual(report['changed'], [])
            self.assertEqual(report['failed'], [])

    def test_invalid_json_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / 'bad.json').write_text('{', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('bad.json', json.loads(result.stdout)['failed'])

    def test_valid_json_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / 'ok.json').write_text('{"ok": true}\n', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 0, result.stdout)
            report = json.loads(result.stdout)
            self.assertIn('ok.json', report['changed'])
            self.assertIn('ok.json', [check['name'] for check in report['checks']])

    def test_committed_env_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / '.env').write_text('SECRET=1\n', encoding='utf-8')
            git(root, 'add', '.env')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('no committed .env files', json.loads(result.stdout)['failed'])

    def test_adr_needs_a_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            adr = root / 'docs' / 'adr'
            adr.mkdir(parents=True)
            (adr / '0001-test.md').write_text('No title\n', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('docs/adr/0001-test.md has a title', json.loads(result.stdout)['failed'])

    @unittest.skipUnless(sys.version_info >= (3, 11), 'tomllib requires Python 3.11+')
    def test_invalid_toml_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / 'bad.toml').write_text('[tools\n', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('bad.toml', json.loads(result.stdout)['failed'])


    def test_a_plan_invariant_missing_from_the_ledger_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            plan_record(root, ['INV-ONE', 'INV-TWO'])
            ledger(root, ['INV-ONE'])

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('plan invariants are in the ledger', json.loads(result.stdout)['failed'])

    def test_a_plan_invariant_in_the_ledger_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            plan_record(root, ['INV-ONE'])
            ledger(root, ['INV-ONE'])

            result = run_validate(root)

            data = json.loads(result.stdout)
            self.assertNotIn('plan invariants are in the ledger', data['failed'])

    def test_without_a_plan_or_ledger_the_check_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)

            result = run_validate(root)

            checks = {one['name']: one for one in json.loads(result.stdout)['checks']}
            self.assertEqual(checks['plan invariants are in the ledger']['status'], 'skipped')
            self.assertEqual(checks['guard artifact is consistent']['status'], 'skipped')

    def test_an_accepting_artifact_that_records_violations_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            artifact(root, decision='accept', exit_code=0, violations=[{'rule_id': 'R'}])

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('guard artifact is consistent', json.loads(result.stdout)['failed'])

    def test_a_consistent_artifact_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            artifact(root, decision='accept', exit_code=0, violations=[])

            result = run_validate(root)

            checks = {one['name']: one for one in json.loads(result.stdout)['checks']}
            self.assertEqual(checks['guard artifact is consistent']['status'], 'pass')

    def test_unreadable_artifact_json_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            path = artifact(root, decision='accept', exit_code=0, violations=[])
            path.write_text('{', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('guard artifact is consistent', json.loads(result.stdout)['failed'])


if __name__ == '__main__':
    unittest.main()
