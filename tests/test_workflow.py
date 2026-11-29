"""Tests for the stateless workflow CLI and stage checks."""
import json
import os
import shutil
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
from workflowlib import guard, steps  # noqa: E402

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


def commit_flags(root, meta):
    """Commit one flags registry, so the range the guard stage reads is a real second commit."""
    path = Path(root) / 'flags.json'
    path.write_text(json.dumps({'flags': {'checkout': meta}}), encoding='utf-8')
    for args in (('add', 'flags.json'), ('commit', '-qm', 'flags')):
        subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
    return path


def accept_artifact(root, **changes):
    """The guard artifact an accepted range leaves behind, as the report writer would."""
    path = Path(root) / '.agents' / 'artifacts' / 'guard' / 'gate.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {'schema': 'foundation.guard/1', 'status': 'pass', 'exit_code': 0, 'decision': 'accept',
            'violations': [], 'gaps': [], 'round': 0}
    body.update(changes)
    path.write_text(json.dumps(body), encoding='utf-8')
    return path


def fake_gate(body='exit 0\n', name='ci-guard'):
    """Put one fake gate binary on PATH for the duration of a `with` block."""
    directory = tempfile.TemporaryDirectory()
    bin_path = Path(directory.name)
    path = bin_path / name
    path.write_text('#!/bin/sh\n' + body, encoding='utf-8')
    path.chmod(0o755)
    previous = os.environ.get('PATH')
    # Prepend, never replace: the run under test still needs git, which lives on the real PATH.
    os.environ['PATH'] = str(bin_path) + (os.pathsep + previous if previous else '')

    class _Restore:
        def __enter__(self):
            return path

        def __exit__(self, *exc):
            if previous is None:
                os.environ.pop('PATH', None)
            else:
                os.environ['PATH'] = previous
            directory.cleanup()
            return False

    return _Restore()


def git_out(root, *args):
    """One git command's stripped stdout, for a fixture that has to name real commits."""
    out = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def guard_repo(root):
    """A repository with two commits, so the base (the first) differs from HEAD."""
    init_repo(root)
    (root / 'work.txt').write_text('work\n', encoding='utf-8')
    for args in (('add', 'work.txt'), ('commit', '-qm', 'work')):
        subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
    return git_out(root, 'rev-parse', 'HEAD~1')


def guard_payload(root, **changes):
    """One gate verdict for the fixture's committed range; a test overrides the field it targets."""
    payload = {'round': 0, 'attempt_cap': 3, 'base': git_out(root, 'rev-parse', 'HEAD~1'),
               'head': git_out(root, 'rev-parse', 'HEAD'), 'status': 'pass', 'reason': None,
               'exit_code': 0, 'violations': [], 'history': [], 'flags': {}, 'gaps': []}
    payload.update(changes)
    return payload


def violation(**changes):
    """One violation as the gate reports it: its route decides the run."""
    one = {'rule_id': 'DIFF_ASSERTION_DROP', 'route': 'reject_to_worker', 'file': 'tests/test_retry.py'}
    one.update(changes)
    return one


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

    def test_every_stage_has_a_prompt_and_a_check(self):
        self.assertEqual(sorted(steps.PROMPTS), sorted(steps.ORDER))
        self.assertEqual(sorted(steps.CHECKS), sorted(steps.ORDER))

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

    def test_apply_advances_to_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_record(root)

            result = run_workflow(root, 'done', '--stage', 'apply',
                                  payload={'changed': ['.agents/foundation.json'],
                                           'approved': ['decisions-record']})

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: GUARD', result.stdout)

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
            accept_artifact(root)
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

    def test_unattended_run_needs_no_human_after_assess(self):
        """discover to DONE: the only stages that talk to a person are interview and assess."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            (root / '.gitignore').write_text('.agents/artifacts/\n', encoding='utf-8')
            write_record(root, accepted=['tests-lint'])
            for args in (('add', '.'), ('commit', '-qm', 'record')):
                subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)

            seen = []
            for stage, payload in (('discover', DISCOVER), ('interview', INTERVIEW)):
                result = run_workflow(root, 'done', '--stage', stage, payload=payload)
                self.assertEqual(result.returncode, 0, result.stderr)
                seen.append([line for line in result.stdout.splitlines() if line.startswith('STEP')][0])
            result = run_workflow(root, 'done', '--stage', 'assess', payload=assess_payload(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

            result = run_workflow(root, 'done', '--stage', 'apply',
                                  payload={'changed': ['.agents/foundation.json'], 'approved': ['tests-lint']})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: GUARD', result.stdout)

            verdict = json.dumps({'status': 'pass', 'exit_code': 0, 'base_ref': 'main', 'stages': {},
                                  'violations': [], 'mutation_summary': None})
            with fake_gate("printf '%%s\\n' '%s'\nexit 0\n" % verdict):
                code, result_verdict = guard.gate(root, git_out(root, 'rev-parse', 'HEAD~1'),
                                                 git_out(root, 'rev-parse', 'HEAD'))
                self.assertEqual(code, 0)
                guard.report(root, dict(result_verdict, round=0, attempt_cap=3,
                                        base=git_out(root, 'rev-parse', 'HEAD~1'),
                                        head=git_out(root, 'rev-parse', 'HEAD'),
                                        history=[], flags={}, gaps=[], reason=None))

            payload = json.loads((root / guard.ARTIFACT).read_text(encoding='utf-8'))
            payload.update(base=git_out(root, 'rev-parse', 'HEAD~1'), head=git_out(root, 'rev-parse', 'HEAD'),
                           history=[], flags={}, gaps=[], reason=None)
            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: VALIDATE', result.stdout)

            result = run_workflow(root, 'done', '--stage', 'validate',
                                  payload={'changed': [], 'passed': [], 'remaining': [], 'outcome': 'complete'})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertEqual(seen, ['STEP: INTERVIEW', 'STEP: ASSESS'])

    def test_absent_gate_ends_blocked_not_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, status='blocked', reason='gate-unavailable', exit_code=None)

            with mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
                if shutil.which(guard.TOOL):
                    self.skipTest('a gate is installed in /usr/bin or /bin; absence cannot be faked')
                self.assertFalse(guard.available(root))
                result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertNotIn('STEP: VALIDATE', result.stdout)

    def test_validate_rejects_complete_without_a_guard_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            payload = {'changed': [], 'passed': [], 'remaining': [], 'outcome': 'complete'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('gate.json` is missing', result.stderr)

    def test_validate_rejects_complete_with_a_blocked_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            accept_artifact(root, status='blocked', decision='blocked', exit_code=None)
            payload = {'changed': [], 'passed': [], 'remaining': [], 'outcome': 'complete'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('is not an accept', result.stderr)

    def test_validate_accepts_complete_after_an_accepted_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            accept_artifact(root)
            payload = {'changed': [], 'passed': [], 'remaining': [], 'outcome': 'complete'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)

    def test_validate_accepts_a_failure_without_an_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            payload = {'changed': [], 'passed': [], 'remaining': [], 'outcome': 'failed'}

            result = run_workflow(root, 'done', '--stage', 'validate', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)

    def test_guard_requires_blocked_when_the_flags_registry_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            commit_flags(root, {'expires_at': '2020-01-01', 'owner': 'ops'})

            with fake_gate('exit 1\n'):
                result = run_workflow(root, 'done', '--stage', 'guard', payload=guard_payload(root))

            self.assertEqual(result.returncode, 1)
            self.assertIn('flags-expired', result.stderr)

    def test_guard_accepts_a_blocked_verdict_when_flags_expired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            commit_flags(root, {'expires_at': '2020-01-01', 'owner': 'ops'})
            payload = guard_payload(root, status='blocked', reason='flags-expired', exit_code=None)

            with fake_gate('exit 1\n'):
                result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)

    def test_guard_blocks_on_a_malformed_flags_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root)
            commit_flags(root, {'expires_at': 'not-a-date', 'owner': 'ops'})
            payload = guard_payload(root, status='blocked', reason='flags-invalid', exit_code=None)

            with fake_gate('exit 2\n'):
                result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)
                stale = run_workflow(root, 'done', '--stage', 'guard', payload=guard_payload(root))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertEqual(stale.returncode, 1)
            self.assertIn('flags-invalid', stale.stderr)

    def test_validate_requires_an_outcome(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_workflow(Path(tmp), 'done', '--stage', 'validate',
                                  payload={'changed': [], 'passed': [], 'remaining': []})

            self.assertEqual(result.returncode, 1)
            self.assertIn('`outcome` must be', result.stderr)


GIT = shutil.which('git')


@unittest.skipUnless(GIT, 'git is not on PATH: the guard stage checks a real commit range')
class GuardStageTests(unittest.TestCase):
    """The gate stage: a committed range, one bounded repair edge, and a blocker that is never green."""

    def test_guard_accept_advances_to_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)

            result = run_workflow(root, 'done', '--stage', 'guard', payload=guard_payload(root))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: VALIDATE', result.stdout)

    def test_guard_repairable_returns_to_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, status='fail', exit_code=3, violations=[violation()])

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('STEP: APPLY', result.stdout)

    def test_guard_tampering_ends_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, status='fail', exit_code=3,
                                    violations=[violation(route='escalate_tampering')])

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertNotIn('STEP: APPLY', result.stdout)

    def test_guard_cap_ends_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, round=3, attempt_cap=3, status='fail', exit_code=3,
                                    violations=[violation()], history=[['DIFF_ASSERTION_DROP'], [], []])

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertNotIn('STEP: APPLY', result.stdout)

    def test_guard_requires_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root)
            payload.pop('round')

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`round` must be an integer', result.stderr)

    def test_guard_history_must_match_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, round=1, status='fail', exit_code=3, violations=[violation()])

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('`history` holds 0 rounds', result.stderr)

    def test_guard_dirty_tree_blocks_not_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            (root / 'wip.txt').write_text('not committed\n', encoding='utf-8')
            payload = guard_payload(root, status='blocked', reason='dirty-tree', exit_code=None)

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertNotIn('STEP: VALIDATE', result.stdout)
            self.assertNotIn('STEP: APPLY', result.stdout)

    def test_guard_claims_pass_on_dirty_tree_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            (root / 'wip.txt').write_text('not committed\n', encoding='utf-8')

            result = run_workflow(root, 'done', '--stage', 'guard', payload=guard_payload(root))

            self.assertEqual(result.returncode, 1)
            self.assertIn('`status` must be `blocked` with `reason` `dirty-tree`', result.stderr)

    def test_guard_head_equals_base_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            head = git_out(root, 'rev-parse', 'HEAD')
            blocked = guard_payload(root, base=head, head=head, status='blocked', reason='no-commit',
                                    exit_code=None)

            result = run_workflow(root, 'done', '--stage', 'guard', payload=blocked)
            claimed = run_workflow(root, 'done', '--stage', 'guard', payload=guard_payload(root, base=head))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('DONE:', result.stdout)
            self.assertNotIn('STEP: VALIDATE', result.stdout)
            self.assertEqual(claimed.returncode, 1)
            self.assertIn('`reason` `no-commit`', claimed.stderr)

    def test_guard_rejects_a_blocked_claim_on_a_clean_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, status='blocked', reason='dirty-tree', exit_code=None)

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('not claimed', result.stderr)

    def test_guard_rejects_a_head_that_is_not_the_run_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guard_repo(root)
            payload = guard_payload(root, head='0' * 40)

            result = run_workflow(root, 'done', '--stage', 'guard', payload=payload)

            self.assertEqual(result.returncode, 1)
            self.assertIn('must equal `HEAD`', result.stderr)


if __name__ == '__main__':
    unittest.main()
