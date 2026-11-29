"""Tests for the gate adapter: fake binaries on a temporary PATH, plus one opt-in round trip."""
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / 'scripts'))
from workflowlib import guard  # noqa: E402


def no_version():
    """Patch the distribution lookup to behave like an installed binary with no metadata."""
    return mock.patch('importlib.metadata.version',
                      side_effect=importlib.metadata.PackageNotFoundError(guard.TOOL))


def known_version(version):
    return mock.patch('importlib.metadata.version', return_value=version)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self._path = os.environ.get('PATH')
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.bin = self.base / 'bin'
        self.bin.mkdir()

    def tearDown(self):
        if self._path is None:
            os.environ.pop('PATH', None)
        else:
            os.environ['PATH'] = self._path
        self._tmp.cleanup()

    def fake(self, body='exit 0\n', name=guard.TOOL):
        """Install a fake gate in a bin directory that becomes the whole PATH."""
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body, encoding='utf-8')
        path.chmod(0o755)
        os.environ['PATH'] = str(self.bin)
        return path

    def record(self, block):
        path = self.root / guard.RECORD
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'kind': 'brownfield', 'guard': block}), encoding='utf-8')
        return path

    def test_available_with_a_matching_pin(self):
        path = self.fake()
        self.record({'pin': 'v1.2.3'})

        with known_version('1.2.3'):
            found = guard.probe(self.root)

        self.assertIs(found['available'], True)
        self.assertEqual(found['path'], str(path))
        self.assertEqual(found['version'], '1.2.3')
        self.assertEqual(found['pin'], 'v1.2.3')
        self.assertIs(found['match'], True)
        self.assertIsNone(found['error'])

    def test_available_with_a_non_matching_pin(self):
        self.fake()
        self.record({'pin': '1.2.2'})

        with known_version('1.2.3'):
            found = guard.probe(self.root)

        self.assertIs(found['available'], True)
        self.assertIs(found['match'], False)

    def test_absent_pin_is_not_a_mismatch(self):
        self.fake()

        found = guard.probe(self.root)

        self.assertIs(found['available'], True)
        self.assertIsNone(found['pin'])
        self.assertIsNone(found['match'])

    def test_unreadable_version_stays_available(self):
        self.fake()
        self.record({'pin': '1.2.3'})

        with no_version():
            found = guard.probe(self.root)

        self.assertIs(found['available'], True)
        self.assertIsNone(found['version'])
        self.assertIsNone(found['match'])
        self.assertIsNone(found['error'])

    def test_probe_runs_gate_help(self):
        log = self.base / 'args'
        self.fake(f'printf "%s\\n" "$@" > "{log}"\nexit 0\n')

        guard.probe(self.root)

        self.assertEqual(log.read_text(encoding='utf-8').splitlines(), ['gate', '--help'])

    def test_missing_binary_is_not_found(self):
        os.environ['PATH'] = str(self.bin)

        found = guard.probe(self.root)

        self.assertIs(found['available'], False)
        self.assertIsNone(found['path'])
        self.assertEqual(found['error'], 'not-found')
        self.assertIs(guard.available(self.root), False)

    def test_probe_exits_clean_without_a_binary(self):
        script = 'import json, sys\nsys.path.insert(0, sys.argv[1])\n'
        script += 'from workflowlib import guard\nprint(json.dumps(guard.probe(sys.argv[2])))\n'
        env = {'PATH': str(self.bin), 'PYTHONPATH': str(ROOT / 'scripts')}

        result = subprocess.run([sys.executable, '-c', script, str(ROOT / 'scripts'), str(self.root)],
                                capture_output=True, text=True, env=env, check=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        found = json.loads(result.stdout)
        self.assertIs(found['available'], False)
        self.assertEqual(found['error'], 'not-found')

    def test_help_exit_one_is_probe_failed(self):
        self.fake('echo "usage: gate" >&2\nexit 1\n')

        found = guard.probe(self.root)

        self.assertIs(found['available'], False)
        self.assertEqual(found['error'], 'probe-failed')

    def test_garbage_help_output_is_not_parsed(self):
        self.fake('echo "not json at all"\nexit 0\n')

        with no_version():
            found = guard.probe(self.root)

        self.assertEqual(set(found), {'available', 'path', 'version', 'pin', 'match', 'error'})
        self.assertIs(found['available'], True)
        self.assertIsNone(found['version'])
        self.assertIsNone(found['error'])

    def test_slow_probe_times_out(self):
        self.fake(f'exec "{sys.executable}" -c "import time; time.sleep(5)"\n')
        started = time.monotonic()

        with mock.patch.object(guard, 'PROBE_TIMEOUT', 0.2):
            found = guard.probe(self.root)

        self.assertIs(found['available'], False)
        self.assertEqual(found['error'], 'probe-timeout')
        self.assertLess(time.monotonic() - started, 5)

    def test_config_defaults_without_a_record(self):
        self.assertEqual(guard.config(self.root),
                         {'pin': None, 'source': None, 'strict': False, 'error': None})

    def test_config_tolerates_malformed_json(self):
        path = self.root / guard.RECORD
        path.parent.mkdir(parents=True)
        path.write_text('{', encoding='utf-8')

        found = guard.config(self.root)

        self.assertEqual(found, {'pin': None, 'source': None, 'strict': False,
                                 'error': 'malformed-record'})

    def test_config_tolerates_a_guard_block_that_is_not_a_dict(self):
        self.record(['v1.2.3'])

        found = guard.config(self.root)

        self.assertEqual(found, {'pin': None, 'source': None, 'strict': False,
                                 'error': 'malformed-guard'})

    def test_config_tolerates_a_pin_of_the_wrong_type(self):
        self.record({'pin': 5})

        found = guard.config(self.root)

        self.assertIsNone(found['pin'])
        self.assertEqual(found['error'], 'malformed-guard')

    def test_config_reads_a_guard_block(self):
        self.record({'pin': 'v1.2.3', 'source': '<your-source>', 'strict': True})

        self.assertEqual(guard.config(self.root),
                         {'pin': 'v1.2.3', 'source': '<your-source>', 'strict': True, 'error': None})

    def test_gate_argv_is_a_list_of_strings(self):
        argv = guard.gate_argv('abc123', 'def456')

        self.assertEqual(argv, ['ci-guard', 'gate', '--base', 'abc123', '--head', 'def456'])
        self.assertTrue(all(isinstance(item, str) for item in argv))
        self.assertEqual(guard.gate_argv('abc', 'def', path='/opt/<your-gate>'),
                         ['/opt/<your-gate>', 'gate', '--base', 'abc', '--head', 'def'])

    def test_render_invariants_renders_an_advisory_ledger(self):
        plan = [{'id': 'retry-coverage', 'files': ['src/retry.py'], 'invariants': ['INV-RETRY-001'],
                 'outcome': 'A retry never re-sends a delivered message.'}]

        text = guard.render_invariants(plan)

        self.assertEqual(text, '\n'.join([
            'version: 1',
            'invariants:',
            '  - id: "INV-RETRY-001"',
            '    status: proposed',
            '    severity: standard',
            '    enforcement: advisory',
            '    verification: unit',
            '    statement: "A retry never re-sends a delivered message."',
            '    rationale: "Derived from approved plan item retry-coverage."',
            '    code_paths: ["src/retry.py"]',
        ]) + '\n')
        self.assertNotIn('required', text)

    def test_render_invariants_is_deterministic(self):
        plan = [{'id': 'b', 'files': ['b.py'], 'invariants': ['INV-B', 'INV-A'], 'outcome': 'B'},
                {'id': 'a', 'files': [], 'invariants': ['INV-C', 'INV-A'], 'outcome': 'A'}]

        first, second = guard.render_invariants(plan), guard.render_invariants(plan)

        self.assertEqual(first, second)
        self.assertEqual(first.count('INV-A'), 1)
        self.assertEqual([line.split('"')[1] for line in first.splitlines() if line.startswith('  - id:')],
                         ['INV-A', 'INV-B', 'INV-C'])

    def test_render_invariants_keeps_an_existing_row_verbatim(self):
        current = '\n'.join(['version: 1', 'invariants:',
                             '  - id: "INV-KEPT"', '    status: active', '    enforcement: required',
                             '    statement: "Hand written."']) + '\n'
        plan = [{'id': 'new', 'files': ['src/x.py'], 'invariants': ['INV-KEPT', 'INV-NEW'], 'outcome': 'X'}]

        text = guard.render_invariants(plan, current=current)

        self.assertTrue(text.startswith(current.rstrip('\n')))
        self.assertEqual(text.count('INV-KEPT'), 1)
        self.assertIn('- id: "INV-NEW"', text)
        self.assertIn('status: active', text)

    def test_render_invariants_appends_nothing_twice(self):
        plan = [{'id': 'one', 'files': [], 'invariants': ['INV-ONE'], 'outcome': 'One'}]
        once = guard.render_invariants(plan)

        self.assertEqual(guard.render_invariants(plan, current=once), once)

    def test_render_invariants_refuses_a_ledger_that_ends_outside_the_list(self):
        current = 'invariants:\n  - id: "INV-A"\n    status: active\nexpiry_defaults: 30\n'

        with self.assertRaises(ValueError):
            guard.render_invariants([{'id': 'x', 'files': [], 'invariants': ['INV-B'], 'outcome': 'B'}],
                                    current=current)

    def test_render_invariants_quotes_text_the_gate_parser_would_split(self):
        plan = [{'id': 'q', 'files': ['a.py'], 'invariants': ['INV-Q'],
                 'outcome': 'Never say "done" # because the dash # is a comment'}]

        text = guard.render_invariants(plan)

        statement = [line for line in text.splitlines() if line.strip().startswith('statement:')][0]
        self.assertTrue(statement.strip().split(' ', 1)[1].startswith(('"', "'")))
        self.assertEqual(statement.count('"') % 2, 0)

    def test_render_task_manifest_is_strict_by_default(self):
        manifest = guard.render_task_manifest(
            {'files': ['src/retry.py', 'tests/test_retry.py'], 'check': ['python', '-m', 'unittest']})

        self.assertEqual(manifest['type'], 'feature')
        self.assertFalse(manifest['allow_test_edit'])
        self.assertEqual(manifest['test_command'], 'python -m unittest')
        self.assertEqual(manifest['protected_globs'], list(guard.SUITE_GLOBS))
        self.assertEqual(manifest['runner_config_globs'], list(guard.RUNNER_GLOBS))

    def test_render_task_manifest_allows_a_test_only_item(self):
        manifest = guard.render_task_manifest({'files': ['tests/test_retry.py'], 'check': None})

        self.assertTrue(manifest['allow_test_edit'])
        self.assertIsNone(manifest['test_command'])

    def test_gate_reads_a_verdict_and_an_echoed_failure(self):
        verdict = json.dumps({'status': 'pass', 'exit_code': 0, 'violations': []})
        self.fake("printf '%%s\\n' '%s'\nexit 0\n" % verdict)

        self.assertEqual(guard.gate(self.root, 'abc', 'def'), (0, json.loads(verdict)))

    def test_gate_keeps_a_nonzero_verdict(self):
        verdict = json.dumps({'status': 'fail', 'exit_code': 3,
                              'violations': [{'rule_id': 'R', 'route': 'reject_to_worker', 'file': 'a.py'}]})
        self.fake("printf '%%s\\n' '%s'\nexit 3\n" % verdict)

        code, result = guard.gate(self.root, 'abc', 'def')

        self.assertEqual(code, 3)
        self.assertEqual(result['status'], 'fail')

    def test_gate_retries_exit_2_once_with_the_same_argv(self):
        verdict = json.dumps({'status': 'pass', 'exit_code': 0, 'violations': []})
        self.fake('if [ -f "$0.count" ]; then printf \'%%s\\n\' \'%s\'; exit 0; '
                  'else : > "$0.count"; exit 2; fi\n' % verdict)

        self.assertEqual(guard.gate(self.root, 'abc', 'def'), (0, json.loads(verdict)))

        self.fake('printf \'%s\\n\' "$*" >> "$0.argv"\nexit 2\n')
        self.assertEqual(guard.gate(self.root, 'abc', 'def'), (2, None))
        argv_file = self.bin / 'ci-guard.argv'
        self.assertEqual(argv_file.read_text(encoding='utf-8').splitlines(),
                         ['gate --base abc --head def'] * 2)

    def test_gate_reports_a_tool_error_as_an_error(self):
        self.fake('printf not-json\nexit 0\n')
        self.assertEqual(guard.gate(self.root, 'abc', 'def'), (2, None))

        with mock.patch.object(guard, 'GATE_TIMEOUT', 0.5):
            self.fake('while :; do :; done\n')
            self.assertEqual(guard.gate(self.root, 'abc', 'def'), (2, None))

    def test_check_flags_returns_the_exit_code_and_its_payload(self):
        self.fake('printf "[ERROR] checkout: expired\\n" >&2\nexit 1\n')

        code, payload = guard.check_flags(self.root, 'flags.json')

        self.assertEqual(code, 1)
        self.assertIn('expired', payload['stderr'])

    def test_decision_reads_the_routes_and_never_a_claim(self):
        self.assertEqual(guard.decision({'status': 'pass', 'violations': []}), 'accept')
        self.assertEqual(guard.decision({'status': 'fail', 'violations': [
            {'route': 'reject_to_worker'}]}), 'repair')
        self.assertEqual(guard.decision({'status': 'fail', 'violations': [
            {'route': 'escalate_tampering'}]}), 'escalate')
        self.assertEqual(guard.decision({'status': 'fail', 'violations': [
            {'route': 'prune_or_migrate'}]}), 'escalate')
        self.assertEqual(guard.decision({'status': 'blocked', 'violations': []}), 'blocked')
        self.assertEqual(guard.decision(None), 'escalate')

    def test_report_writes_the_artifact_under_an_ignored_path(self):
        path = guard.report(self.root, {'status': 'pass', 'exit_code': 0, 'violations': [], 'round': 0})

        self.assertEqual(path, self.root / guard.ARTIFACT)
        written = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(written['decision'], 'accept')
        self.assertEqual(written['schema'], 'foundation.guard/1')

    def test_report_keeps_the_tree_clean(self):
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=self.root, check=True)
        subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=self.root, check=True)
        (self.root / '.gitignore').write_text(''.join(
            ['%s\n' % line for line in ('.agents/artifacts/', 'state/', 'mise.local.toml', '.env',
                                        '.env.*', '!.env.example', '__pycache__/', '*.pyc', '.ruff_cache/')]),
            encoding='utf-8')
        subprocess.run(['git', 'add', '.gitignore'], cwd=self.root, check=True)
        subprocess.run(['git', 'commit', '-qm', 'seed'], cwd=self.root, check=True)

        guard.report(self.root, {'status': 'pass', 'exit_code': 0, 'violations': []})

        status = subprocess.run(['git', 'status', '--porcelain'], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), '')

    def test_no_shipped_file_names_a_machine_a_repo_or_a_pin(self):
        """The skill is copied into other repos: nothing it ships may encode where or what it came from."""
        import re
        hosts = ('api.github.com', 'docs.renovatebot.com')  # public contracts, not an operator's host
        semver = re.compile(r'\b\d+\.\d+\.\d+\b')
        shipped = [ROOT / 'SKILL.md', *sorted((ROOT / 'scripts').glob('*.py')),
                   *sorted((ROOT / 'scripts' / 'workflowlib').glob('*.py')),
                   *sorted((ROOT / 'references').glob('*.md')),
                   *sorted((ROOT / 'assets').rglob('*'))]
        for path in shipped:
            if path.is_dir() or path.suffix not in ('.py', '.md', '.toml', '.json', '.yml', '.yaml'):
                continue
            text = path.read_text(encoding='utf-8')
            with self.subTest(path=path.name):
                for pattern in (r'/home/', r'/Users/', r'~/\.'):
                    self.assertNotRegex(text, pattern)
                # The scp form with a real host is an operator's repo; `git@host:owner/name` is a shape.
                self.assertNotRegex(text, r'git@[\w.-]+\.[a-z]{2,}:')
                # Only a dotted host is a real one; `https://host/owner/name` is a shape.
                for found in re.findall(r'https?://([\w.-]*\.[\w.-]+)', text):
                    self.assertIn(found, hosts, '%s names a host' % path.name)
                for line in text.splitlines():
                    if guard.TOOL in line:
                        self.assertIsNone(semver.search(line), '%s pins a gate version' % path.name)

    def test_check_flags_argv_is_a_list_of_strings(self):
        argv = guard.check_flags_argv('flags.json')

        self.assertEqual(argv, ['ci-guard', 'check-flags', 'flags.json'])
        self.assertTrue(all(isinstance(item, str) for item in argv))
        self.assertEqual(guard.check_flags_argv('flags.json', path='/opt/<your-gate>'),
                         ['/opt/<your-gate>', 'check-flags', 'flags.json'])


def real_binary():
    """The gate on PATH, or None: the ledger round trip is proven against it when it exists."""
    return shutil.which(guard.TOOL)


@unittest.skipUnless(real_binary(), 'no gate binary on PATH: the rendered-ledger round trip is unproven')
class RealBinaryTests(unittest.TestCase):
    def test_rendered_ledger_is_read_by_a_real_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for args in (('init', '-q'), ('config', 'user.email', 'test@example.com'),
                         ('config', 'user.name', 'Test')):
                subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
            (root / 'src').mkdir()
            (root / 'src' / 'retry.py').write_text('def retry():\n    return 1\n', encoding='utf-8')
            (root / 'tests').mkdir()
            (root / 'tests' / 'test_retry.py').write_text(
                '@inv INV-RETRY-001\n@tier unit\ndef test_retry():\n    assert True\n', encoding='utf-8')
            ledger = root / guard.LEDGER
            ledger.parent.mkdir(parents=True)
            ledger.write_text(guard.render_invariants([{'id': 'retry', 'files': ['src/retry.py'],
                                                       'invariants': ['INV-RETRY-001'],
                                                       'outcome': 'One retry only.'}]), encoding='utf-8')
            for args in (('add', '.'), ('commit', '-qm', 'base')):
                subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
            base = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True)
            (root / 'src' / 'retry.py').write_text('def retry():\n    return 2\n', encoding='utf-8')
            for args in (('add', '.'), ('commit', '-qm', 'head')):
                subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
            head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True)

            code, verdict = guard.gate(root, base.stdout.strip(), head.stdout.strip())

            self.assertIsNotNone(verdict, 'the gate could not read the rendered ledger')
            stages = verdict.get('stages') or {}
            self.assertNotIn('ledger_reconcile', [one.get('stage') for one in verdict.get('violations') or []])
            self.assertIn('ledger_reconcile', json.dumps(stages))


if __name__ == '__main__':
    unittest.main()
