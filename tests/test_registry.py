"""Tests for the capability registry."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'scripts' / 'audit.py'

sys.path.insert(0, str(ROOT / 'scripts'))
from workflowlib import registry  # noqa: E402


class RegistryTests(unittest.TestCase):
    def test_ids_are_kebab_case(self):
        for cap in registry.REGISTRY:
            self.assertRegex(cap, r'^[a-z][a-z0-9]*(-[a-z0-9]+)*$')

    def test_sixteen_capabilities(self):
        self.assertEqual(len(registry.REGISTRY), 16)

    def test_credentials_managed_sits_right_after_secrets_excluded(self):
        ids = list(registry.REGISTRY)
        self.assertEqual(ids.index('credentials-managed'), ids.index('secrets-excluded') + 1)

    def test_credentials_managed_is_enforced_by_secrets_and_check(self):
        self.assertEqual(registry.REGISTRY['credentials-managed']['enforced_by'], ('secrets', 'check'))

    def test_secrets_is_reported_but_never_required(self):
        self.assertIn('secrets', registry.TASK_REPORTED)
        self.assertNotIn('secrets', registry.TASK_REQUIRED)

    def test_guardrails_sits_right_after_ci_checks(self):
        ids = list(registry.REGISTRY)
        self.assertEqual(ids.index('guardrails'), ids.index('ci-checks') + 1)

    def test_guardrails_is_enforced_by_guard_and_check(self):
        self.assertEqual(registry.REGISTRY['guardrails']['enforced_by'], ('guard', 'check'))

    def test_guard_is_reported_but_never_required(self):
        self.assertIn('guard', registry.TASK_REPORTED)
        self.assertNotIn('guard', registry.TASK_REQUIRED)
        for names in registry.TASK_CAPS.values():
            self.assertNotIn('guard', names)

    def test_every_entry_states_an_outcome_and_evidence(self):
        for cap, entry in registry.REGISTRY.items():
            with self.subTest(cap=cap):
                self.assertEqual(set(entry), {'outcome', 'evidence', 'enforced_by'})
                self.assertTrue(entry['outcome'].strip())
                self.assertIsInstance(entry['evidence'], list)
                if cap != 'logging-health':
                    self.assertTrue(entry['evidence'], 'only an entry with no file signal may be empty')

    def test_markers_sit_outside_the_ladder(self):
        self.assertEqual(registry.LADDER, ('none', 'detected', 'configured', 'enforced'))
        self.assertEqual(set(registry.LADDER) & set(registry.MARKERS), set())

    def test_enforced_by_names_are_task_names(self):
        task_names = set(registry.TASK_REQUIRED) | set(registry.TASK_REPORTED)
        for cap, entry in registry.REGISTRY.items():
            for name in entry['enforced_by'] or ():
                self.assertIn(name, task_names, cap)

    def test_audit_reports_exactly_the_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, str(AUDIT), '--root', tmp], capture_output=True, text=True)
        report = json.loads(out.stdout)
        self.assertEqual(set(report['capabilities']), set(registry.REGISTRY))
        for cap, claim in report['capabilities'].items():
            with self.subTest(cap=cap):
                self.assertIn(claim['level'], set(registry.LADDER) | set(registry.MARKERS))
                self.assertEqual(claim['outcome'], registry.REGISTRY[cap]['outcome'])


if __name__ == '__main__':
    unittest.main()
