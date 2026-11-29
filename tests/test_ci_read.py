"""Tests for the read-only Actions read-back envelope in scripts/ci_read.py."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_READ = ROOT / 'scripts' / 'ci_read.py'
SHA = 'a' * 40
REPO = 'o/r'
RUN_ID = 7
TOKEN = 'ghp_fake_00000000000000000000000000000000'
TOKEN_ENVS = ('ACTION_TOKEN', 'GITHUB_TOKEN', 'GH_TOKEN')


class Handler(BaseHTTPRequestHandler):
    """Serve canned responses by path and record every request it saw."""

    def do_GET(self):
        path = self.path.split('?')[0]
        self.server.seen.append((path, dict(self.headers)))
        self.server.requested.append(self.path)
        status, headers, body = self.server.routes.get(path, (404, {}, b'{"message": "Not Found"}'))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FakeApi:
    """A local stand-in for the Actions API: canned routes, one thread, no network."""

    def __init__(self):
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.httpd.daemon_threads = True
        self.httpd.routes = {}
        self.httpd.seen = []
        self.httpd.requested = []
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       kwargs={'poll_interval': 0.05}, daemon=True)

    @property
    def url(self):
        return 'http://127.0.0.1:%d' % self.httpd.server_address[1]

    @property
    def routes(self):
        return self.httpd.routes

    @property
    def seen(self):
        return self.httpd.seen

    @property
    def requested(self):
        """Every request target as sent, query string included."""
        return self.httpd.requested

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *error):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)
        return False


def reply(payload, status=200, headers=None):
    return status, dict(headers or {}), json.dumps(payload).encode('utf-8')


def run_payload(run_id=RUN_ID, conclusion='success', status='completed', sha=SHA, name='CI'):
    return {'id': run_id, 'html_url': 'https://github.com/o/r/actions/runs/%d' % run_id, 'event': 'push',
            'status': status, 'conclusion': conclusion, 'head_sha': sha, 'created_at': '2026-01-02T03:04:05Z',
            'name': name, 'path': '.github/workflows/ci.yml'}


def step(number, name, conclusion):
    return {'number': number, 'name': name, 'status': 'completed', 'conclusion': conclusion}


def job(job_id, name, conclusion, *steps):
    return {'id': job_id, 'name': name, 'status': 'completed', 'conclusion': conclusion, 'steps': list(steps)}


def jobs_payload(*items):
    return {'total_count': len(items), 'jobs': list(items)}


def annotation(level, path, line, title, message):
    return {'path': path, 'start_line': line, 'annotation_level': level, 'title': title, 'message': message}


def api_routes(run, jobs=None, annotations=None):
    table = {
        '/repos/o/r/actions/runs': reply({'total_count': 1, 'workflow_runs': [run]}),
        '/repos/o/r/actions/runs/%d' % run['id']: reply(run),
    }
    if jobs is not None:
        table['/repos/o/r/actions/runs/%d/jobs' % run['id']] = reply(jobs)
    for job_id, body in (annotations or {}).items():
        table['/repos/o/r/check-runs/%d/annotations' % job_id] = reply(body)
    return table


def zip_bytes(files):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, 'w') as handle:
        for name, text in files.items():
            handle.writestr(name, text)
    return buffer.getvalue()


def env_without_token(token=TOKEN):
    env = {name: value for name, value in os.environ.items() if name not in TOKEN_ENVS}
    if token:
        env['ACTION_TOKEN'] = token
    return env


def run_at(root, api_url, *args, token=TOKEN):
    return subprocess.run(
        [sys.executable, str(CI_READ), '--root', str(root), '--api-url', api_url, *args],
        env=env_without_token(token), capture_output=True, text=True, check=False,
    )


def run_ci(api_url, *args, token=TOKEN):
    """Run the script against a fake API; --repo and --commit are supplied unless the case needs git."""
    options = list(args)
    if '--repo' not in options:
        options += ['--repo', REPO]
    if '--commit' not in options:
        options += ['--commit', SHA]
    with tempfile.TemporaryDirectory() as tmp:
        return run_at(Path(tmp), api_url, *options, token=token)


def init_repo(root, remote):
    for args in (('init', '-q'), ('config', 'user.email', 'test@example.com'), ('config', 'user.name', 'Test')):
        subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
    (root / 'seed.txt').write_text('seed\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'seed.txt'], cwd=root, capture_output=True, check=True)
    subprocess.run(['git', 'commit', '-qm', 'seed'], cwd=root, capture_output=True, check=True)
    subprocess.run(['git', 'remote', 'add', 'origin', remote], cwd=root, capture_output=True, check=True)


def head(root):
    return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True).stdout.strip()


class CiReadTests(unittest.TestCase):
    def test_success_exits_zero(self):
        run = run_payload()
        jobs = jobs_payload(job(11, 'python-guardrails', 'success', step(1, 'ruff', 'success')))
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report['available'])
        self.assertEqual(report['reason'], 'success')
        self.assertEqual(report['run']['conclusion'], 'success')
        self.assertEqual(report['run']['url'], 'https://github.com/o/r/actions/runs/7')
        self.assertEqual(report['jobs'][0]['failed_steps'], [])
        self.assertEqual(report['correction']['route'], 'none')

    def test_failed_lint_step_and_annotation_route_to_the_worker(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(11, 'python-guardrails', 'failure',
                                step(1, 'Install ruff and tach', 'success'),
                                step(2, 'ruff', 'failure')))
        notes = {11: [annotation('failure', 'tests/test_guard.py', 12, 'ruff', 'F401 unused import')]}
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs, notes))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report['available'])
        self.assertEqual(report['reason'], 'failure')
        self.assertEqual(report['jobs'][0]['failed_steps'], [{'number': 2, 'name': 'ruff', 'conclusion': 'failure'}])
        self.assertEqual(report['annotations'], [{'level': 'failure', 'path': 'tests/test_guard.py', 'line': 12,
                                                  'title': 'ruff', 'message': 'F401 unused import'}])
        correction = report['correction']
        self.assertEqual(correction['route'], 'reject_to_worker')
        self.assertEqual(correction['capability'], 'tests-lint')
        self.assertIn('step:ruff', correction['reasons'])
        self.assertIn('mise run lint', correction['next_actions'])
        self.assertNotIn(TOKEN, result.stdout)

    def test_tampering_escalates(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(12, 'protected-suite', 'failure', step(1, 'Run protected suite', 'failure')))
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['correction']['route'], 'escalate_tampering')
        self.assertIsNone(report['correction']['capability'])
        self.assertIn('job:protected-suite', report['correction']['reasons'])
        self.assertTrue(any(gap.startswith('annotations unavailable') for gap in report['gaps']), report['gaps'])

    def test_flags_route_is_a_user_decision(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(13, 'Feature-Flag TTL Check', 'failure',
                                step(1, 'Validate feature-flag manifest', 'failure')))
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs, {13: []}))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 1, result.stdout)
        correction = json.loads(result.stdout)['correction']
        self.assertEqual(correction['route'], 'prune_or_migrate')
        self.assertIsNone(correction['capability'])
        self.assertIn('ci-guard check-flags flags.json', correction['next_actions'])

    def test_unknown_failure_needs_review(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(14, 'mystery', 'failure', step(1, 'do a thing', 'failure')))
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs, {14: []}))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['correction']['route'], 'review_required')
        self.assertIsNone(report['correction']['capability'])
        self.assertEqual(report['correction']['reasons'], [])
        self.assertTrue(any(gap.startswith('unrouted:') for gap in report['gaps']), report['gaps'])

    def test_workflow_narrows_the_run(self):
        other = run_payload(run_id=8, name='CI')
        guard = run_payload(run_id=9, conclusion='failure', name='Guardrails')
        routes = {
            '/repos/o/r/actions/runs': reply({'total_count': 2, 'workflow_runs': [other, guard]}),
            '/repos/o/r/actions/runs/9': reply(guard),
            '/repos/o/r/actions/runs/9/jobs': reply(jobs_payload(job(11, 'ruff', 'failure',
                                                                    step(1, 'ruff', 'failure')))),
            '/repos/o/r/check-runs/11/annotations': reply([]),
        }
        with FakeApi() as api:
            api.routes.update(routes)
            result = run_ci(api.url, '--workflow', 'guard')

        self.assertEqual(result.returncode, 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['workflow'], 'Guardrails')
        self.assertEqual(report['run']['id'], 9)

    def test_no_token_makes_no_request(self):
        for remote in ('git@github.com:o/r.git', 'https://github.com/o/r.git'):
            with self.subTest(remote=remote), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                init_repo(root, remote)
                with FakeApi() as api:
                    result = run_at(root, api.url, token=None)

                    self.assertEqual(api.seen, [])

                self.assertEqual(result.returncode, 2, result.stdout)
                report = json.loads(result.stdout)
                self.assertFalse(report['available'])
                self.assertEqual(report['reason'], 'no-token')
                self.assertEqual(report['repo'], REPO)
                self.assertEqual(report['commit'], head(root))

    def test_unauthorized_is_undeterminable(self):
        routes = {'/repos/o/r/actions/runs': reply({'message': 'Bad credentials: ' + TOKEN}, status=401)}
        with FakeApi() as api:
            api.routes.update(routes)
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertFalse(report['available'])
        self.assertEqual(report['reason'], 'unauthorized')
        self.assertNotIn(TOKEN, result.stdout + result.stderr)

    def test_no_run_for_the_commit(self):
        routes = {'/repos/o/r/actions/runs': reply({'workflow_runs': [run_payload(sha='b' * 40)]})}
        with FakeApi() as api:
            api.routes.update(routes)
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertFalse(report['available'])
        self.assertEqual(report['reason'], 'no-run')
        self.assertTrue(report['gaps'][0].startswith('no run for ' + SHA), report['gaps'])

    def test_abbreviated_commit_resolves_to_the_full_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root, 'git@github.com:o/r.git')
            full = head(root)
            short = full[:7]
            run = run_payload(sha=full)
            jobs = jobs_payload(job(11, 'python-guardrails', 'success', step(1, 'ruff', 'success')))
            with FakeApi() as api:
                api.routes.update(api_routes(run, jobs))
                result = run_at(root, api.url, '--commit', short)
                requested = list(api.requested)

        self.assertNotEqual(short, full)
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report['available'])
        self.assertEqual(report['reason'], 'success')
        self.assertEqual(report['commit'], full)
        self.assertEqual(report['run']['id'], RUN_ID)
        self.assertEqual(requested[0], '/repos/o/r/actions/runs?head_sha=%s&per_page=50' % full)

    def test_unresolvable_commit_is_passed_through(self):
        pushed = 'b' * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_repo(root, 'git@github.com:o/r.git')
            with FakeApi() as api:
                api.routes.update({'/repos/o/r/actions/runs': reply({'workflow_runs': [run_payload()]})})
                result = run_at(root, api.url, '--commit', pushed)
                requested = list(api.requested)

        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertFalse(report['available'])
        self.assertEqual(report['reason'], 'no-run')
        self.assertEqual(report['commit'], pushed)
        self.assertEqual(requested, ['/repos/o/r/actions/runs?head_sha=%s&per_page=50' % pushed])
        self.assertTrue(report['gaps'][0].startswith('no run for ' + pushed), report['gaps'])

    def test_no_wait_reports_an_incomplete_run(self):
        run = run_payload(status='in_progress', conclusion=None)
        with FakeApi() as api:
            api.routes.update(api_routes(run))
            result = run_ci(api.url, '--no-wait')

        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['reason'], 'incomplete')
        self.assertEqual(report['run']['status'], 'in_progress')

    def test_zero_timeout_reports_an_incomplete_run(self):
        run = run_payload(status='queued', conclusion=None)
        with FakeApi() as api:
            api.routes.update(api_routes(run))
            result = run_ci(api.url, '--timeout', '0')

        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['reason'], 'incomplete')
        self.assertIn('after 0s', report['gaps'][0])

    def test_artifact_reports_one_bounded_file(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(11, 'ruff', 'failure', step(1, 'ruff', 'failure')))
        report_json = json.dumps({'status': 'fail', 'violations': ['INV_UNCOVERED'] * 20})
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs, {11: []}))
            api.routes['/repos/o/r/actions/runs/7/artifacts'] = reply({'artifacts': [
                {'name': 'ci-guard-report', 'expired': False, 'archive_download_url': api.url + '/archive/7'}]})
            api.routes['/archive/7'] = (302, {'Location': api.url + '/archive/7.zip'}, b'')
            api.routes['/archive/7.zip'] = (200, {'Content-Type': 'application/zip'},
                                            zip_bytes({'ci-guard-report.json': report_json}))
            result = run_ci(api.url, '--artifact', 'ci-guard-report', '--max-text', '60')

            headers = dict(api.seen)

        self.assertEqual(result.returncode, 1, result.stdout)
        artifact = json.loads(result.stdout)['artifact']
        self.assertEqual(artifact['name'], 'ci-guard-report')
        self.assertEqual(artifact['file'], 'ci-guard-report.json')
        self.assertEqual(artifact['entries'], 1)
        self.assertFalse(artifact['truncated'])
        self.assertTrue(artifact['text'].startswith('{"status": "fail"'), artifact['text'])
        self.assertLessEqual(len(artifact['text']), 63)
        self.assertNotIn('Authorization', headers['/archive/7.zip'])

    def test_token_is_never_printed(self):
        run = run_payload(conclusion='failure')
        jobs = jobs_payload(job(11, 'ruff', 'failure', step(1, 'ruff', 'failure')))
        notes = {11: [annotation('failure', '.github/workflows/ci.yml', 4, 'auth', 'token ' + TOKEN + ' rejected')]}
        with FakeApi() as api:
            api.routes.update(api_routes(run, jobs, notes))
            result = run_ci(api.url)

        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        self.assertIn('***', result.stdout)


if __name__ == '__main__':
    unittest.main()
