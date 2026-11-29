"""Architecture checks: import edges, standard library only, and syntax."""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
PACKAGE = SCRIPTS / 'workflowlib'
LOCAL = {'cli', 'flow', 'guard', 'registry', 'steps', 'storage'}

FALLBACK_STDLIB = {
    'argparse', 'contextlib', 'datetime', 'fnmatch', 'hashlib', 'importlib', 'json', 'os',
    'pathlib', 're', 'shlex', 'shutil', 'subprocess', 'sys', 'time',
}
STDLIB = set(getattr(sys, 'stdlib_module_names', ())) or FALLBACK_STDLIB


def source_files():
    return [SCRIPTS / 'audit.py', SCRIPTS / 'validate.py', SCRIPTS / 'workflow.py', *PACKAGE.glob('*.py')]


def parse(path):
    return ast.parse(path.read_text(encoding='utf-8'), filename=str(path))


def local_imports(path):
    """Modules of this package that `path` imports (relative, or absolute `workflowlib`)."""
    found = set()
    for node in ast.walk(parse(path)):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level and node.module:
            found.add(node.module.split('.')[0])
        elif node.level or (node.module or '').startswith('workflowlib'):
            found.update(alias.name for alias in node.names)
    return found


def top_level_imports(path):
    names = set()
    for node in parse(path).body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or '').split('.')[0])
    return names


class ImportTests(unittest.TestCase):
    def test_flow_only_imports_steps_and_storage(self):
        self.assertEqual(local_imports(PACKAGE / 'flow.py'), {'steps', 'storage'})

    def test_steps_imports_only_the_registry_and_the_gate(self):
        self.assertEqual(local_imports(PACKAGE / 'steps.py'), {'guard', 'registry'})

    def test_other_modules_have_no_local_imports(self):
        for name in ('cli', 'guard', 'registry', 'storage'):
            self.assertEqual(local_imports(PACKAGE / f'{name}.py'), set(), name)

    def test_scripts_import_only_the_standard_library(self):
        local = LOCAL | {'workflowlib'}
        for path in source_files():
            self.assertLessEqual(top_level_imports(path) - local, STDLIB, path.name)

    def test_every_script_compiles(self):
        for path in source_files():
            with self.subTest(path=path.name):
                compile(path.read_text(encoding='utf-8'), str(path), 'exec')


if __name__ == '__main__':
    unittest.main()
