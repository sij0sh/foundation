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


def inventory(root, text):
    """A credential inventory written verbatim, so each test states the shape it is judging."""
    path = root / '.agents' / 'credentials.yaml'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


GOOD_ENTRY = '''TOKEN:
  purpose: read runs
  owner: operator
  storage: env
  scopes: actions:read
  verify: mise run ci-read
'''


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

    def credential_check(self, root):
        checks = {one['name']: one for one in json.loads(run_validate(root).stdout)['checks']}
        return checks['credential inventory is complete']

    def test_no_inventory_is_skipped_not_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)

            result = run_validate(root)

            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(self.credential_check(root)['status'], 'skipped')

    def test_a_complete_inventory_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY)
            (root / '.env.example').write_text('TOKEN=<your-token>\n', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(self.credential_check(root)['status'], 'pass')

    def test_a_missing_owner_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, 'TOKEN:\n  purpose: x\n  storage: env\n  scopes: none\n  verify: y\n')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('TOKEN is missing owner', self.credential_check(root)['detail'])

    def test_a_field_that_could_hold_a_value_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY + '  value: tooken\n')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('carry no meaning', self.credential_check(root)['detail'])

    def test_an_expired_credential_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY + '  expires_at: 2000-01-01\n')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('TOKEN expired on 2000-01-01', self.credential_check(root)['detail'])

    def test_a_future_expiry_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY + '  expires_at: 2999-01-01\n')

            self.assertEqual(self.credential_check(root)['status'], 'pass')

    def test_a_documented_variable_missing_from_the_inventory_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY)
            (root / '.env.example').write_text('TOKEN=<your-token>\nOTHER=<your-other>\n', encoding='utf-8')

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('OTHER', self.credential_check(root)['detail'])

    def test_a_bad_cadence_and_storage_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, GOOD_ENTRY.replace('storage: env', 'storage: laptop')
                      .replace('verify: mise run ci-read', 'verify: mise run ci-read\n  rotation: often'))

            detail = self.credential_check(root)['detail']

            self.assertIn('stores in laptop', detail)
            self.assertIn('rotation often is not a cadence', detail)

    def test_an_inventory_that_names_nothing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            inventory(root, '# nothing yet\n')

            self.assertEqual(self.credential_check(root)['detail'], 'inventory lists no credentials')

    def test_the_shipped_template_fails_until_it_is_answered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            template = ROOT / 'assets' / 'credentials.example.yaml'
            inventory(root, template.read_text(encoding='utf-8'))

            result = run_validate(root)

            self.assertEqual(result.returncode, 1)
            self.assertIn('is still a placeholder', self.credential_check(root)['detail'])

    def test_this_repos_own_inventory_passes(self):
        self.assertEqual(self.credential_check(ROOT)['status'], 'pass')


if __name__ == '__main__':
    unittest.main()
