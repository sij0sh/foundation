"""Tests for the stateless workflow CLI and stage checks."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / 'scripts' / 'workflow.py'
AUDIT = ROOT / 'scripts' / 'audit.py'

sys.path.insert(0, str(ROOT / 'scripts'))
from workflowlib import steps  # noqa: E402

DISCOVER = {'kind': 'brownfield', 'maturity': 'prototype', 'mode': 'plan'}
INTERVIEW = {'questions_asked': 0, 'decisions': {}}
RECORD = {'kind': 'brownfield', 'maturity': 'prototype', 'maturity_target': 'production',
          'decisions': {}, 'accepted': ['decisions-record'], 'declined': [], 'deferred': [],
          'updated': '2026-11-06'}  # extra keys are allowed beside the six required ones


def run_workflow(root, *args, payload=None, cwd=None):
    return subprocess.run(
        [sys.executable, str(WORKFLOW), '--root', str(root), *args],
        cwd=cwd or root,
        input=None if payload is None else json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def capabilities(root):
    """Every registry id at the level the audit derives for this root."""
    out = subprocess.run([sys.executable, str(AUDIT), '--root', str(root)], capture_output=True, text=True)
    report = json.loads(out.stdout)
    return {cap: {'level': claim['level'], 'evidence': claim['note'] or claim['outcome']}
            for cap, claim in report['capabilities'].items()}


def write_record(root, accepted=('decisions-record',)):
    path = Path(root) / '.agents' / 'foundation.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(RECORD, accepted=list(accepted))), encoding='utf-8')


def init_repo(root):
    for args in (('init', '-q'), ('config', 'user.email', 'test@example.com'), ('config', 'user.name', 'Test')):
        subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
    (root / 'seed.txt').write_text('seed\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'seed.txt'], cwd=root, capture_output=True, check=True)
    subprocess.run(['git', 'commit', '-qm', 'seed'], cwd=root, capture_output=True, check=True)


def plan_item(**changes):
    """One plan item in the shape assess approves; a test overrides the field it targets."""
    item = {'id': 'retry-coverage', 'capability': 'tests-lint',
            'outcome': 'The retry helper stops at its budget.',
            'files': ['src/retry.py', 'tests/test_retry.py'], 'invariants': ['INV-RETRY-001'],
            'check': ['python', '-m', 'unittest'], 'evidence': ['tests/test_retry.py']}
    item.update(changes)
    return item


def autonomy(**changes):
    """The autonomy contract bounding one run; a test overrides the field it targets."""
    block = {'level': 'unattended', 'approver': 'operator', 'attempt_cap': 2,
             'write_allow': ['src/**', 'tests/**', '.agents/foundation.json'],
             'command_allow': [['python', '-m', 'unittest'], ['git', 'add', '--', 'src/retry.py'],
                               ['git', 'commit', '-m', 'foundation: retry-coverage']],
             'commit': {'allowed': True, 'message_prefix': 'foundation: '}}
    block.update(changes)
    return block


def assess_payload(root, **changes):
    """A plan-mode payload approving one item, with its plan and the bounds it runs under."""
    bounds = autonomy()
    payload = {'mode': 'plan', 'capabilities': capabilities(root), 'approved': ['tests-lint'],
               'run': [list(argv) for argv in bounds['command_allow']],
               'plan': {'items': [plan_item()]}, 'autonomy': bounds}
    payload.update(changes)
    return payload


class WorkflowTests(unittest.TestCase):
    def test_start_prints_the_first_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'start')

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: DISCOVER', result.stdout)
            self.assertIn('done --stage discover', result.stdout)

    def test_done_requires_a_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'done')

            self.assertEqual(result.returncode, 1)
            self.assertIn('pass `--stage S`', result.stderr)

    def test_status_is_unavailable_without_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'status')

            self.assertEqual(result.returncode, 1)
            self.assertIn('Stateless', result.stderr)

    def test_discover_rejects_an_unknown_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(
                Path(tmp), 'done', '--stage', 'discover',
                payload={'kind': 'library', 'maturity': 'prototype', 'mode': 'plan'},
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn('`kind` must be one of', result.stderr)

    def test_discover_audits_the_run_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seen = {}

            def fake_run(script, where):
                seen['call'] = (script, where)
                return 0, {'root': str(root.resolve()), 'capabilities': {}}

            with mock.patch.object(steps, '_run', fake_run):
                steps.check_discover({}, dict(DISCOVER), root)

            self.assertEqual(seen['call'], ('audit.py', root))

    def test_discover_reads_the_run_root_not_the_cwd(self):
        with tempfile.TemporaryDirectory() as root_tmp, tempfile.TemporaryDirectory() as cwd_tmp:
            root = Path(root_tmp)
            init_repo(root)
            (root / '.env').write_text('SECRET=1\n', encoding='utf-8')
            subprocess.run(['git', 'add', '-f', '.env'], cwd=root, capture_output=True, check=True)
            seen = {}
            real = steps._run

            def spy(script, where):
                code, report = real(script, where)
                seen['report'] = report
                return code, report

            cwd = Path.cwd()
            try:
                os.chdir(cwd_tmp)
                with mock.patch.object(steps, '_run', spy):
                    steps.check_discover({}, dict(DISCOVER), root)
            finally:
                os.chdir(cwd)

            self.assertEqual(seen['report']['root'], str(root.resolve()))
            self.assertEqual(seen['report']['warnings'], ['tracked env file: .env'])

    def test_discover_rejects_a_report_for_another_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(steps, '_run', lambda script, where: (0, {'root': '/elsewhere',
                                                                            'capabilities': {}})):
                with self.assertRaises(ValueError):
                    steps.check_discover({}, dict(DISCOVER), root)

    def test_discover_fails_for_a_missing_root_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'no-such-root'

            result = run_workflow(missing, 'done', '--stage', 'discover', payload=DISCOVER, cwd=tmp)

            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn('audit.py failed', result.stderr)

    def test_interview_limits_questions_to_five(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(
                Path(tmp), 'done', '--stage', 'interview',
                payload={'questions_asked': 6, 'decisions': {}},
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn('`questions_asked` must be an integer from 0 to 5', result.stderr)

    def test_assess_requires_every_capability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            incomplete = capabilities(root)
            incomplete.pop('adrs')
            result = run_workflow(
                root, 'done', '--stage', 'assess',
                payload={'mode': 'plan', 'capabilities': incomplete, 'approved': [], 'run': []},
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn('missing: adrs', result.stderr)

    def test_assess_rejects_a_level_above_the_derived_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claimed = capabilities(root)
            claimed['ci-checks'] = {'level': 'configured', 'evidence': 'assumed'}
            result = run_workflow(
                root, 'done', '--stage', 'assess',
                payload={'mode': 'plan', 'capabilities': claimed, 'approved': [], 'run': []},
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn('the audit derives at most', result.stderr)

    def test_assess_rejects_na_without_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claimed = capabilities(root)
            claimed['adrs'] = {'level': 'n/a', 'evidence': 'no decisions yet'}
            result = run_workflow(
                root, 'done', '--stage', 'assess',
                payload={'mode': 'plan', 'capabilities': claimed, 'approved': [], 'run': []},
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn('did not approve it', result.stderr)

    def test_assess_accepts_na_when_the_user_approves_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claimed = capabilities(root)
            claimed['adrs'] = {'level': 'n/a', 'evidence': 'no decisions yet'}
            result = run_workflow(
                root, 'done', '--stage', 'assess',
                payload={'mode': 'plan', 'capabilities': claimed, 'approved': ['adrs'], 'run': []},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

    def test_assess_accepts_a_plan_with_autonomy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = run_workflow(root, 'done', '--stage', 'assess', payload=assess_payload(root))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

    def test_assess_accepts_the_payload_written_before_the_guardrails_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claimed = capabilities(root)
            claimed.pop('guardrails')
            payload = {'mode': 'plan', 'capabilities': claimed, 'approved': [], 'run': []}

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)

    def test_assess_matches_run_commands_written_as_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, run=[' '.join(argv) for argv in autonomy()['command_allow']])

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

    def test_assess_rejects_unattended_without_an_approver(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, autonomy=autonomy(approver=''))

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('needs a non-empty `approver`', result.stderr)

    def test_assess_rejects_a_plan_file_outside_the_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, plan={'items': [plan_item(files=['../outside.py'])]})

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`files` outside the project root', result.stderr)

    def test_assess_rejects_a_plan_file_outside_the_write_allow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, autonomy=autonomy(write_allow=['tests/**', '.agents/foundation.json']))

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('does not cover plan `files`: src/retry.py', result.stderr)

    def test_assess_rejects_a_write_allow_glob_beyond_the_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            globs = autonomy()['write_allow'] + ['docs/**']
            payload = assess_payload(root, autonomy=autonomy(write_allow=globs))

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('may add only the record', result.stderr)

    def test_assess_rejects_a_write_allow_glob_that_starts_at_the_root(self):
        for glob in ('**', '**/*.py'):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                payload = assess_payload(root, autonomy=autonomy(write_allow=[glob]))

                result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

                self.assertEqual(result.returncode, 1, glob)
                self.assertIn('unanchored', result.stderr)

    def test_assess_rejects_a_command_allow_entry_outside_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            commands = autonomy()['command_allow'] + [['rm', '-rf', 'build']]
            payload = assess_payload(root, autonomy=autonomy(command_allow=commands))

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('not in `run`: rm -rf build', result.stderr)

    def test_assess_rejects_commit_without_a_git_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, autonomy=autonomy(command_allow=[['python', '-m', 'unittest']]))

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('["git", "add", "--", ...]', result.stderr)

    def test_assess_rejects_a_command_that_skips_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = ['git', 'commit', '-m', 'foundation: retry-coverage', '--no-verify']
            payload = assess_payload(root, run=autonomy()['command_allow'] + [command])
            payload['autonomy'] = autonomy(command_allow=payload['run'])

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`--no-verify`', result.stderr)

    def test_assess_rejects_a_plan_item_the_user_did_not_approve(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, plan={'items': [plan_item(capability='adrs')]})

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('did not approve it', result.stderr)

    def test_assess_rejects_a_plan_item_with_an_unknown_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, plan={'items': [plan_item(owner='operator')]})

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('has unknown keys: owner', result.stderr)

    def test_assess_rejects_a_check_written_as_a_shell_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = assess_payload(root, plan={'items': [plan_item(check='python -m unittest')]})

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`check` must be an argv list', result.stderr)

    def test_assess_rejects_a_plan_in_audit_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {'mode': 'audit', 'capabilities': capabilities(root), 'approved': ['decisions-record'],
                       'run': [], 'plan': {'items': [plan_item()]}}

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`plan` is only legal in plan mode', result.stderr)

    def test_assess_rejects_autonomy_in_audit_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {'mode': 'audit', 'capabilities': capabilities(root), 'approved': ['decisions-record'],
                       'run': [], 'autonomy': autonomy()}

            result = run_workflow(root, 'done', '--stage', 'assess', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`autonomy` is only legal in plan mode', result.stderr)

    def test_full_run_ends_when_nothing_is_approved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assess = {'mode': 'plan', 'capabilities': capabilities(root), 'approved': [], 'run': []}

            first = run_workflow(root, 'done', '--stage', 'discover', payload=DISCOVER)
            second = run_workflow(root, 'done', '--stage', 'interview', payload=INTERVIEW)
            third = run_workflow(root, 'done', '--stage', 'assess', payload=assess)

            self.assertIn('STEP: INTERVIEW', first.stdout)
            self.assertIn('STEP: ASSESS', second.stdout)
            self.assertIn('DONE:', third.stdout)

    def test_approved_item_advances_to_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assess = {'mode': 'plan', 'capabilities': capabilities(root),
                      'approved': ['decisions-record'], 'run': []}

            run_workflow(root, 'done', '--stage', 'discover', payload=DISCOVER)
            run_workflow(root, 'done', '--stage', 'interview', payload=INTERVIEW)
            result = run_workflow(root, 'done', '--stage', 'assess', payload=assess)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

    def test_apply_requires_the_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'done', '--stage', 'apply',
                                  payload={'changed': ['.agents/foundation.json'], 'approved': []})

            self.assertEqual(result.returncode, 1)
            self.assertIn('.agents/foundation.json must exist', result.stderr)

    def test_apply_accepts_a_written_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_record(root)

            result = run_workflow(root, 'done', '--stage', 'apply',
                                  payload={'changed': ['.agents/foundation.json'],
                                           'approved': ['decisions-record']})

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: VALIDATE', result.stdout)

    def test_apply_rejects_an_unaccepted_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_record(root, accepted=[])

            result = run_workflow(root, 'done', '--stage', 'apply',
                                  payload={'changed': ['.agents/foundation.json'], 'approved': ['adrs']})

            self.assertEqual(result.returncode, 1)
            self.assertIn('missing from `accepted`', result.stderr)

    def test_apply_rejects_a_path_outside_the_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_record(root)

            result = run_workflow(root, 'done', '--stage', 'apply',
                                  payload={'changed': ['../outside.txt'], 'approved': []})

            self.assertEqual(result.returncode, 1)
            self.assertIn('outside the project root', result.stderr)

    def test_validate_rejects_complete_with_a_failing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / 'bad.json').write_text('{', encoding='utf-8')
            payload = {'changed': ['bad.json'], 'passed': [], 'remaining': [], 'outcome': 'complete'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('must be `failed`', result.stderr)

    def test_validate_accepts_a_reported_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / 'bad.json').write_text('{', encoding='utf-8')
            payload = {'changed': ['bad.json'], 'passed': [], 'remaining': ['bad.json'],
                       'outcome': 'failed'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)

    def test_validate_requires_an_outcome(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'done', '--stage', 'validate',
                                  payload={'changed': [], 'passed': [], 'remaining': []})

            self.assertEqual(result.returncode, 1)
            self.assertIn('`outcome` must be', result.stderr)


if __name__ == '__main__':
    unittest.main()
