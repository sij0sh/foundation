#!/usr/bin/env python3
"""Read back one pushed commit's GitHub Actions result as a single bounded JSON envelope.

Read-only: a handful of HTTP GETs against the Actions API plus local git facts. Nothing is written,
pushed, retried or executed, and raw run logs are never fetched: jobs, step conclusions, check-run
annotations and one optional artifact are reduced to a bounded envelope that names the failing step
and its correction route. The only network calls are GETs to --api-url.

Printed JSON: {schema, available, reason, repo, commit, workflow, run, jobs, annotations, artifact,
correction, gaps}. Exit 0 means a run for that exact commit completed with conclusion "success";
1 means such a run completed with any other conclusion; 2 means the result is undeterminable
(no token, 401/403/404/422, rate limit, network error, no run, still running after --timeout).
available is false on every exit-2 path, so it is never read as a pass.
An abbreviated --commit is resolved to a full sha by local git before any request; when local git
cannot resolve it (a sha never fetched here, or not a commit at all) the argument is used exactly as
given, so nothing new can fail.

Token: ACTION_TOKEN, else GITHUB_TOKEN, else GH_TOKEN. It is never printed, logged or stored, and
is redacted from any error body that echoes it. Without a token no HTTP request is made.
Python 3.9+; standard library only.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

SCHEMA = 'foundation.ci-read/1'
TOKEN_ENVS = ('ACTION_TOKEN', 'GITHUB_TOKEN', 'GH_TOKEN')
CLEAN = ('success', 'skipped', 'neutral')
API_URL = 'https://api.github.com'
ACCEPT = 'application/vnd.github+json'
API_VERSION = '2022-11-28'
USER_AGENT = 'foundation-ci-read'
REQUEST_TIMEOUT = 30
MAX_BODY = 1024 * 1024
MAX_JOBS = 100
MAX_ANNOTATIONS = 50
MAX_ENTRIES = 50
MAX_ARCHIVE = 4 * 1024 * 1024
MAX_UNZIPPED = 1024 * 1024
MIN_POLL = 0.05
MAX_REASONS = 8
# A resolved commit is a full object id: 40 hex characters, or 64 in a sha256 repository.
FULL_SHA = r'^[0-9a-f]{40}([0-9a-f]{24})?$'

# Precedence order: routes that can never become an automatic code repair first, then the
# capability-bound repairs, cheapest feedback first. The first rule with any signal wins.
# Each rule is (route, capability, signal pattern, next argv-level actions).
RULES = (
    ('escalate_tampering', None, r'protected-suite|runner-config|tamper|escalate_tampering',
     ['git diff origin/main...HEAD -- .github .harness', 'ci-guard gate --base origin/main --head HEAD']),
    ('escalate_environment', None, r'\binstall|\bauth|\btoken|\bsecret|\bcheckout',
     ['gh auth status', 'gh secret list']),
    ('prune_or_migrate', None, r'\bflags?\b|check-flags|flag-ttl|sync-flags',
     ['ci-guard check-flags flags.json', 'git diff origin/main...HEAD -- flags.json']),
    ('review_mutants', None, r'mutation|mutant|kill-rate',
     ['ci-guard gate --base origin/main --head HEAD --mutation-report mutation.json']),
    ('reject_to_worker', 'tests-lint', r'\b(lint|ruff|eslint|prettier)\b',
     ['mise run lint', 'mise run test', 'ci-guard gate --base origin/main --head HEAD']),
    ('reject_to_worker', 'tests-lint', r'\b(tests?|unittest|pytest|vitest|jest)\b',
     ['mise run test', 'mise run lint', 'ci-guard gate --base origin/main --head HEAD']),
    ('reject_to_worker', 'architecture-boundaries', r'\b(tach|dependency-cruiser|knip|architecture)\b',
     ['mise run check', 'ci-guard gate --base origin/main --head HEAD']),
)
# Nothing matched: a human decides; never a silent pass and never a guessed repair.
UNROUTED = ('review_required', None, ['ci-guard gate --base origin/main --head HEAD', 'git log -1 --stat'])


class ApiError(Exception):
    """A read that could not be completed: reason is a machine token, detail a bounded message."""

    def __init__(self, reason, detail=''):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class _DropAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """Follow GitHub's archive redirect without carrying the token to the storage host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if request is not None:
            request.remove_header('Authorization')
            request.unredirected_hdrs.pop('Authorization', None)
        return request


class Api:
    """Bearer-authenticated, bounded GETs against one API base url."""

    def __init__(self, base, token):
        self.base = base.rstrip('/')
        self.token = token
        self.opener = urllib.request.build_opener()

    def headers(self):
        return {'Accept': ACCEPT, 'Authorization': 'Bearer ' + self.token,
                'X-GitHub-Api-Version': API_VERSION, 'User-Agent': USER_AGENT}

    def get(self, path):
        raw = self.read(urllib.request.Request(self.base + path, headers=self.headers()))
        try:
            return json.loads(raw.decode('utf-8', 'replace'))
        except ValueError:
            raise ApiError('bad-response', 'response is not JSON')

    def read(self, request):
        try:
            with self.opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                return response.read(MAX_BODY)
        except urllib.error.HTTPError as error:
            raise self.failure(error)
        except OSError as error:
            raise ApiError('network', str(error))

    def download(self, url):
        opener = urllib.request.build_opener(_DropAuthOnRedirect())
        try:
            with opener.open(urllib.request.Request(url, headers=self.headers()), timeout=REQUEST_TIMEOUT) as res:
                return res.read(MAX_ARCHIVE)
        except urllib.error.HTTPError as error:
            raise self.failure(error)
        except OSError as error:
            raise ApiError('network', str(error))

    def failure(self, error):
        try:
            body = error.read(MAX_BODY).decode('utf-8', 'replace').strip()
        except OSError:
            body = ''
        reason = {401: 'unauthorized', 403: 'forbidden', 404: 'not-found', 422: 'unprocessable'}.get(error.code)
        remaining = (error.headers or {}).get('X-RateLimit-Remaining')
        if error.code == 429 or (error.code == 403 and (remaining == '0' or 'rate limit' in body.lower())):
            reason = 'rate-limit'
        detail = body
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get('message'):
            detail = str(payload['message'])
        return ApiError(reason or 'http-%d' % error.code, detail[:200])


def envelope():
    return {
        'schema': SCHEMA,
        'available': False,
        'reason': '',
        'repo': None,
        'commit': None,
        'workflow': None,
        'run': None,
        'jobs': [],
        'annotations': [],
        'artifact': None,
        'correction': {'route': 'review_required', 'capability': None, 'reasons': [], 'next_actions': []},
        'gaps': [],
    }


def clip(text, limit):
    """Bound one text field so no single value can flood an agent's context."""
    text = '' if text is None else str(text)
    return text[:limit] + ('...' if len(text) > limit else '')


def git(root, *args):
    try:
        out = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-C', str(root), *args],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return out.stdout.strip() if out.returncode == 0 else ''


def resolve_commit(root, commit):
    """The full sha for an abbreviated commit-ish, or the argument unchanged when local git cannot."""
    full = git(root, 'rev-parse', '--verify', '--quiet', '%s^{commit}' % commit)
    return full if re.match(FULL_SHA, full) else commit


def repo_from_url(url):
    """owner/name from git@host:owner/name.git, ssh://host/owner/name, or https://host/owner/name.git."""
    text = (url or '').strip()
    if not text:
        return None
    if '://' in text:
        path = urllib.parse.urlsplit(text).path
    elif ':' in text:
        path = text.split(':', 1)[1]
    else:
        path = text
    parts = [part for part in path.split('/') if part]
    if len(parts) < 2:
        return None
    name = parts[-1][:-4] if parts[-1].endswith('.git') else parts[-1]
    repo = parts[-2] + '/' + name
    return repo if re.match(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$', repo) else None


def token_from_env(environ=None):
    env = os.environ if environ is None else environ
    for name in TOKEN_ENVS:
        value = (env.get(name) or '').strip()
        if value:
            return value
    return ''


def summarise_run(item):
    """The envelope's run record: html_url is the human url, never the API url."""
    return {'id': item.get('id'), 'url': item.get('html_url') or item.get('url'), 'event': item.get('event'),
            'status': item.get('status'), 'conclusion': item.get('conclusion'),
            'head_sha': item.get('head_sha'), 'created_at': item.get('created_at')}


def pick_run(runs, commit, workflow):
    """Newest run whose head_sha is this exact commit, optionally narrowed to one workflow."""
    matching = [item for item in runs if item.get('head_sha') == commit]
    if workflow:
        needle = workflow.lower()
        matching = [item for item in matching
                    if needle in ' '.join(str(item.get(key) or '') for key in ('name', 'display_title', 'path')).lower()]
    return max(matching, key=lambda item: item.get('created_at') or '', default=None)


def read_jobs(api, repo, run_id, gaps):
    data = api.get('/repos/%s/actions/runs/%s/jobs?per_page=100' % (repo, run_id))
    jobs, failed = [], []
    for item in (data.get('jobs') or [])[:MAX_JOBS]:
        steps = [{'number': step.get('number'), 'name': step.get('name'), 'conclusion': step.get('conclusion')}
                 for step in (item.get('steps') or []) if step.get('conclusion') not in CLEAN]
        jobs.append({'name': item.get('name'), 'conclusion': item.get('conclusion'), 'failed_steps': steps})
        if steps or item.get('conclusion') not in CLEAN:
            failed.append((item.get('id'), item.get('name')))
    if not jobs:
        gaps.append('no jobs reported for run %s' % run_id)
    return jobs, failed


def read_annotations(api, repo, failed, gaps, max_text):
    """Flatten check-run annotations for the failed jobs; a job id is the check-run id."""
    notes = []
    for job_id, _ in failed:
        if job_id is None:
            continue
        try:
            data = api.get('/repos/%s/check-runs/%s/annotations' % (repo, job_id))
        except ApiError as error:
            gaps.append('annotations unavailable for job %s: %s' % (job_id, error.reason))
            continue
        for item in (data if isinstance(data, list) else [])[:MAX_ANNOTATIONS]:
            notes.append({'level': item.get('annotation_level'), 'path': item.get('path'),
                          'line': item.get('start_line'), 'title': clip(item.get('title'), max_text),
                          'message': clip(item.get('message'), max_text)})
    if len(notes) > MAX_ANNOTATIONS:
        del notes[MAX_ANNOTATIONS:]
        gaps.append('annotations truncated at %d' % MAX_ANNOTATIONS)
    return notes


def read_archive(blob, name, max_text, gaps):
    """One file out of one artifact archive, bounded in entries, decompressed bytes and text."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except (zipfile.BadZipFile, OSError):
        gaps.append('artifact is not a readable zip: %s' % name)
        return None
    entries = [entry for entry in archive.infolist() if not entry.is_dir()][:MAX_ENTRIES]
    if not entries:
        gaps.append('artifact has no files: %s' % name)
        return None
    stem = Path(name).stem
    entry = next((item for item in entries if name in item.filename or Path(item.filename).stem == stem), entries[0])
    try:
        with archive.open(entry) as handle:
            raw = handle.read(MAX_UNZIPPED + 1)
    except (OSError, RuntimeError, zipfile.BadZipFile):
        gaps.append('artifact file is unreadable: %s' % entry.filename)
        return None
    return {'name': name, 'file': entry.filename, 'entries': len(entries), 'bytes': entry.file_size,
            'truncated': len(raw) > MAX_UNZIPPED,
            'text': clip(raw[:MAX_UNZIPPED].decode('utf-8', 'replace'), max_text)}


def read_artifact(api, repo, run_id, name, max_text, gaps):
    data = api.get('/repos/%s/actions/runs/%s/artifacts' % (repo, run_id))
    items = [item for item in (data.get('artifacts') or [])
             if item.get('name') == name and not item.get('expired')]
    if not items:
        gaps.append('artifact not found: %s' % name)
        return None
    url = items[0].get('archive_download_url')
    if not url:
        gaps.append('artifact has no download url: %s' % name)
        return None
    try:
        blob = api.download(url)
    except ApiError as error:
        gaps.append('artifact download failed for %s: %s' % (name, error.reason))
        return None
    return read_archive(blob, name, max_text, gaps)


def signals(jobs, annotations):
    """(kind, label, haystack) for every failing job, failing step and failure-level annotation."""
    found = []
    for job in jobs:
        if job['conclusion'] in CLEAN:
            continue
        found.append(('job', job['name'], job['name'] or ''))
        for step in job['failed_steps']:
            found.append(('step', step['name'], step['name'] or ''))
    for note in annotations:
        if note['level'] != 'failure':
            continue
        found.append(('annotation', note['title'] or note['path'],
                      ' '.join(part for part in (note['title'], note['message']) if part)))
    return found


def classify(found):
    """First matching rule wins; every matched signal becomes a bounded, argv-level reason."""
    for route, capability, pattern, actions in RULES:
        hits = [item for item in found if re.search(pattern, item[2], re.IGNORECASE)]
        if hits:
            reasons = []
            for kind, label, _ in hits:
                reason = clip('%s:%s' % (kind, label), 120)
                if reason not in reasons:
                    reasons.append(reason)
            return route, capability, reasons[:MAX_REASONS], list(actions)
    return UNROUTED[0], UNROUTED[1], [], list(UNROUTED[2])


def read_back(api, args, report, token):
    repo, commit = report['repo'], report['commit']
    listing = api.get('/repos/%s/actions/runs?head_sha=%s&per_page=50' % (repo, urllib.parse.quote(commit)))
    chosen = pick_run(listing.get('workflow_runs') or [], commit, args.workflow)
    if chosen is None:
        report['reason'] = 'no-run'
        suffix = ' in workflow ~ %s' % args.workflow if args.workflow else ''
        report['gaps'].append('no run for %s%s' % (commit, suffix))
        return emit(report, 2, token)

    report['workflow'] = chosen.get('name') or args.workflow
    run = summarise_run(chosen)
    deadline = time.monotonic() + max(args.timeout, 0.0)
    while run['status'] != 'completed':
        if not args.wait or time.monotonic() >= deadline:
            break
        time.sleep(min(max(args.poll, MIN_POLL), max(deadline - time.monotonic(), MIN_POLL)))
        run = summarise_run(api.get('/repos/%s/actions/runs/%s' % (repo, run['id'])))
    report['run'] = run
    if run['status'] != 'completed':
        report['reason'] = 'incomplete'
        report['gaps'].append('run %s is %s after %gs' % (run['id'], run['status'], args.timeout))
        return emit(report, 2, token)

    jobs, failed = read_jobs(api, repo, run['id'], report['gaps'])
    report['jobs'] = jobs
    report['annotations'] = read_annotations(api, repo, failed, report['gaps'], args.max_text)
    if args.artifact:
        report['artifact'] = read_artifact(api, repo, run['id'], args.artifact, args.max_text, report['gaps'])
    if run['conclusion'] == 'success':
        report['correction'] = {'route': 'none', 'capability': None, 'reasons': [], 'next_actions': []}
        report.update(available=True, reason='success')
        return emit(report, 0, token)

    found = signals(jobs, report['annotations'])
    route, capability, reasons, actions = classify(found)
    if route == 'review_required':
        hint = '%s:%s' % (found[0][0], found[0][1]) if found else 'no failing job, step or annotation'
        report['gaps'].append('unrouted: ' + clip(hint, 120))
    report['correction'] = {'route': route, 'capability': capability, 'reasons': reasons,
                            'next_actions': actions}
    report.update(available=True, reason=run['conclusion'] or 'unknown')
    return emit(report, 1, token)


def emit(report, code, token=None):
    """Print the envelope once. The token is scrubbed from the whole payload as a last guard."""
    text = json.dumps(report, indent=2)
    if token:
        text = text.replace(token, '***')
    print(text)
    return code


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.', help='project root')
    parser.add_argument('--repo', help='owner/name (default: the origin remote of --root)')
    parser.add_argument('--commit', help='commit sha (default: HEAD of --root)')
    parser.add_argument('--workflow', help='workflow name substring')
    parser.add_argument('--wait', dest='wait', action='store_true', default=True,
                        help='wait for the run to complete (default)')
    parser.add_argument('--no-wait', dest='wait', action='store_false', help='read the run as it is now')
    parser.add_argument('--timeout', type=float, default=300.0, help='seconds to wait for completion')
    parser.add_argument('--poll', type=float, default=10.0, help='seconds between polls')
    parser.add_argument('--api-url', default=API_URL, help='API base url')
    parser.add_argument('--artifact', help='artifact name to download and extract one file from')
    parser.add_argument('--max-text', dest='max_text', type=int, default=2000, help='cap per text field')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    root = Path(args.root)
    report = envelope()
    report['repo'] = args.repo or repo_from_url(git(root, 'remote', 'get-url', 'origin'))
    # A short or named --commit would match nothing in the runs list, so resolve it locally first.
    commit = resolve_commit(root, args.commit) if args.commit else git(root, 'rev-parse', 'HEAD')
    report['commit'] = commit or None
    report['workflow'] = args.workflow
    token = token_from_env()
    if not report['repo']:
        report['reason'] = 'no-repo'
        report['gaps'].append('pass --repo owner/name or set an origin remote')
        return emit(report, 2, token)
    if not report['commit']:
        report['reason'] = 'no-commit'
        report['gaps'].append('pass --commit <sha> or commit a change first')
        return emit(report, 2, token)
    if not token:
        report['reason'] = 'no-token'
        report['gaps'].append('export ACTION_TOKEN (Actions: read-only, Metadata: read-only)')
        return emit(report, 2)
    try:
        return read_back(Api(args.api_url, token), args, report, token)
    except ApiError as error:
        report['reason'] = error.reason
        if error.detail:
            report['gaps'].append(clip(error.detail, args.max_text))
        return emit(report, 2, token)


if __name__ == '__main__':
    sys.exit(main())
