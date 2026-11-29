"""Tests for the inert gate probe: a fake binary on a temporary PATH, never a real gate."""
import importlib.metadata
import json
import os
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

    def test_check_flags_argv_is_a_list_of_strings(self):
        argv = guard.check_flags_argv('flags.json')

        self.assertEqual(argv, ['ci-guard', 'check-flags', 'flags.json'])
        self.assertTrue(all(isinstance(item, str) for item in argv))
        self.assertEqual(guard.check_flags_argv('flags.json', path='/opt/<your-gate>'),
                         ['/opt/<your-gate>', 'check-flags', 'flags.json'])


if __name__ == '__main__':
    unittest.main()
