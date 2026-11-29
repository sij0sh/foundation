"""The capability registry: one definition per capability, consumed by `audit.py` and the stage checks.

`LADDER` is the only ordered axis; `MARKERS` sit outside it and are never compared.
Each entry states the outcome, the files that count as evidence (empty means the audit cannot judge
from files) and the task names that would enforce it (`None` where the audit cannot infer wiring).
"""
LADDER = ('none', 'detected', 'configured', 'enforced')
MARKERS = ('unavailable', 'n/a')
TASK_REQUIRED = ('setup', 'test', 'lint')      # plus 'build' when a packaging manifest exists
TASK_REPORTED = ('dev', 'check', 'guard', 'arch', 'verify', 'release', 'deploy', 'smoke',
                 'secrets')  # optional; never 'missing'
# Task names whose real commands are the capability itself, not just its wiring.
TASK_CAPS = {'one-command-setup': ('setup',), 'tests-lint': ('test', 'lint')}
# A command wires architecture enforcement only when it names the declared tool or config.
BOUNDARY_WIRING = ('importlinter', 'import-linter', 'lint-imports', 'dependency-cruiser', 'depcruise',
                   'archunit', 'arch-test', 'boundar', 'openapi', 'schema')
# A command wires credential handling only when it scans for secrets or reads the inventory.
SECRET_WIRING = ('gitleaks', 'detect-secrets', 'detect_secrets', 'trufflehog', 'git-secrets', 'gitsecret',
                 'sops', 'secretlint', 'credentials.yaml', 'validate.py')

REGISTRY = {
    'runtime-versions': {
        'outcome': 'Runtime and tool versions pinned in a committed config (e.g. mise.toml)',
        'evidence': ['mise.toml', '.mise.toml', '.tool-versions', '.nvmrc', '.node-version', '.python-version',
                     'rust-toolchain.toml', 'flake.nix', '.devcontainer/devcontainer.json'],
        'enforced_by': None,
    },
    'lockfiles': {
        'outcome': 'Dependency lockfiles committed',
        'evidence': ['package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'bun.lockb', 'uv.lock', 'poetry.lock',
                     'Pipfile.lock', 'go.sum', 'Cargo.lock', 'Gemfile.lock', 'composer.lock', 'mise.lock'],
        'enforced_by': None,
    },
    'one-command-setup': {
        'outcome': 'One command installs tools/deps and starts local dev; README setup steps match config',
        'evidence': ['mise.toml', '.mise.toml', 'Makefile', 'justfile', 'Taskfile.yml', 'compose.yaml',
                     'compose.yml', 'docker-compose.yml', 'docker-compose.yaml',
                     '.devcontainer/devcontainer.json'],
        'enforced_by': None,
    },
    'tests-lint': {
        'outcome': 'Automated tests and linting runnable locally',
        'evidence': ['tests', 'test', '__tests__', 'spec', '.eslintrc*', 'eslint.config.*', 'ruff.toml',
                     '.golangci.*', 'biome.json', '.pre-commit-config.yaml', 'pytest.ini', 'vitest.config.*',
                     'jest.config.*'],
        'enforced_by': ('test', 'lint'),
    },
    'ci-checks': {
        'outcome': 'CI runs the same checks on every pull request',
        'evidence': ['.github/workflows/*.y*ml', '.gitlab-ci.yml', '.circleci/config.yml', 'azure-pipelines.yml',
                     'Jenkinsfile', '.buildkite/*'],
        'enforced_by': None,
    },
    'guardrails': {
        'outcome': 'Diff-scoped gate enforces invariants, tests and architecture on every change',
        'evidence': ['.harness/invariants.yaml', 'flags.json', '.githooks/pre-push',
                     '.github/workflows/ci-guardrails.yml'],
        'enforced_by': ('guard', 'check'),
    },
    'dependency-updates': {
        'outcome': 'Automated dependency and tool update PRs',
        'evidence': ['renovate.json', 'renovate.json5', '.renovaterc*', '.github/renovate.json*',
                     '.github/dependabot.yml'],
        'enforced_by': None,
    },
    'architecture-doc': {
        'outcome': 'Architecture overview documented (diagram as code)',
        'evidence': ['docs/architecture*', 'ARCHITECTURE.md', 'docs/**/*.mmd', '**/*.dsl', '**/*.puml'],
        'enforced_by': None,
    },
    'architecture-boundaries': {
        'outcome': 'Declared module boundaries enforced by an ecosystem tool wired into a task or CI step',
        'evidence': ['.importlinter', '.dependency-cruiser.*', '**/*ArchTest.*', '**/*ArchitectureTest.*',
                     'openapi*.y*ml', '**/schema/*.json'],
        'enforced_by': ('arch', 'check'),
    },
    'adrs': {
        'outcome': 'Important decisions recorded as ADRs',
        'evidence': ['docs/adr/*', 'docs/decisions/*', 'adr/*', 'doc/adr/*'],
        'enforced_by': None,
    },
    'db-migrations': {
        'outcome': 'Database schema changes versioned as migrations',
        'evidence': ['**/migrations/*', 'prisma/schema.prisma', 'atlas.hcl', 'flyway.conf', 'alembic.ini',
                     'db/migrate/*'],
        'enforced_by': None,
    },
    'secrets-excluded': {
        'outcome': 'Secrets kept out of Git; .env.example documents variables',
        'evidence': ['.gitignore', '.env.example', '.env.sample', '.sops.yaml', '.gitleaks.toml'],
        'enforced_by': None,
    },
    'credentials-managed': {
        'outcome': 'Every credential named, owned, scoped and dated in a committed inventory that holds no values',
        'evidence': ['.agents/credentials.yaml', '.env.example', '.env.sample'],
        'enforced_by': ('secrets', 'check'),
    },
    'deployment-doc': {
        'outcome': 'Deployment process documented and automated where it exists',
        'evidence': ['docs/deploy*', 'DEPLOY*.md', '.github/workflows/deploy*', 'Procfile', 'fly.toml',
                     'render.yaml', 'vercel.json', 'app.yaml', 'Dockerfile'],
        'enforced_by': None,
    },
    'logging-health': {
        'outcome': 'Structured logging and a health check',
        'evidence': [],
        'enforced_by': None,
    },
    'declarative-infra': {
        'outcome': 'Infrastructure managed declaratively where infrastructure exists',
        'evidence': ['**/*.tf', '**/*.tofu', 'Pulumi.yaml', 'cdk.json', '**/Chart.yaml', '**/kustomization.yaml'],
        'enforced_by': None,
    },
}
