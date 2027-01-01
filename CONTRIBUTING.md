# Contributing to Evidence Lab

Thank you for your interest in contributing to Evidence Lab! This document provides guidelines and instructions for contributing to the project.

## 📋 Table of Contents

- [Requirements for Acceptable Contributions](#requirements-for-acceptable-contributions)
- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Setup](#development-setup)
- [Pre-commit Hooks](#pre-commit-hooks)
- [CLAUDE.md (AI Assistant Context)](#claudemd-ai-assistant-context)
- [Security](#security)
- [Making Changes](#making-changes)
- [Commit Guidelines](#commit-guidelines)
- [Testing](#testing)
- [Evaluation](#evaluation)
- [Performance Tests](#performance-tests)
- [GitHub Actions (CI)](#github-actions-ci)
- [Pull Request Process](#pull-request-process)
- [Issue Guidelines](#issue-guidelines)
- [Code Style](#code-style)

## ✅ Requirements for Acceptable Contributions

All contributions must meet the following requirements before they will be accepted:

1. **Pre-commit hooks pass** — install and run `pre-commit` before opening a pull request (see [Pre-commit Hooks](#pre-commit-hooks)). This is mandatory, not optional. Hooks enforce formatting, linting, type checking, complexity limits, and secret detection.

2. **Coding standards** — Python code must conform to the style enforced by our toolchain:
   - **Formatting**: `black` (line length 100)
   - **Import order**: `isort`
   - **Linting**: `flake8` (with `flake8-bugbear`, `flake8-comprehensions`, `pep8-naming`)
   - **Type annotations**: `mypy` with full Optional checking enforced (no implicit Optional)
   - **Security**: `bandit` (medium and high severity findings fail the build)
   - **Complexity**: cyclomatic complexity ≤ 10, cognitive complexity ≤ 15, maintainability index ≥ 20 per file (enforced by `scripts/quality/code_metrics.py`)

3. **Tests** — new features must include unit tests; bug fixes should include a regression test. Run `pytest tests/unit/` before submitting.

4. **No secrets or credentials** — `detect-secrets` and `gitleaks` run on every commit. Never commit API keys, tokens, or passwords.

5. **Commit messages** — follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `ci:`, etc.).

6. **Documentation** — a change that users or administrators see (a screen or control, a setting, an environment variable, a `config.json` field, API or MCP behaviour, a deployment option, a removed feature) updates the online docs in `docs/` in the same pull request; a new page also goes in `docs/docs.json`. The checklist is [.github/review/docs-check.md](.github/review/docs-check.md), and the `docs-check` workflow fails a pull request whose docs are missing, then opens a pull request into its branch with them written, to review and merge.

7. **UI changes work on a phone and a desktop** — check each changed screen at 390×844 and 1440×900 against [.github/review/ux-review.md](.github/review/ux-review.md). `tests/integration/test_ui_layout.py` fails on sideways overflow, text under 12 px, serious accessibility violations, tap targets under 24 px and covered controls. It runs with every release's integration tests, not on pull requests, so run it against your own dev server before you open the pull request: `UI_BASE_URL=http://localhost:3000 pytest --noconftest tests/integration/test_ui_layout.py`. The automatic UX review comment on pull requests is paused.

8. **Pull request target** — open every PR against `main`. Nothing is committed to `main` directly. (Only a patch for an older release goes to its `release-X.Y` branch; see [Release Process](#release-process).)

If any of these requirements are not met, CI will fail and the PR will not be merged until the issues are resolved.

## 🤝 Code of Conduct

By participating in this project, you agree to abide by our [Code of Conduct](CODE_OF_CONDUCT.md). Please treat all community members with respect and create a welcoming environment for everyone.

Please read our [Code of Conduct](CODE_OF_CONDUCT.md) before contributing to ensure a positive and inclusive community experience.

## 🚀 Getting Started

### Prerequisites

- Python 3.12 or higher
- Git
- A GitHub account

### Fork and Clone

1. Fork the repository on GitHub
2. Clone your fork locally:
   ```bash
   git clone https://github.com/YOUR-USERNAME/evidencelab-ai.git
   cd evidencelab-ai
   ```
3. Add the upstream repository:
   ```bash
   git remote add upstream https://github.com/ORIGINAL-OWNER/evidencelab-ai.git
   ```

### 💻 Development Setup

See main README.

## 🔧 Pre-commit Hooks

We use pre-commit hooks to ensure code quality and consistency. **This is required for all contributors.**
This mirrors the CI `code-quality` job. Code metrics run as part of pre-commit and
fail if any file is rated **bad** (see [Code Complexity Checks](#code-complexity-checks)).

As with most recent repositories, the code in the repo was developed with AI-assistance (mostly Claude in Cursor, with a sprinkling of GitHub Copilot). This is only possible with the use of comprehensive unit and integration tests, as well as code quality automated tests, very importantly to include code complexity validation as AI can tend to make things hard to follow and support. So please ensure pre-commit hooks are activated if using AI to code. Thanks!

### Install Pre-commit

```bash
# One time
python3.12 -m venv .venv

# Activate your virtual environment first
source .venv/bin/activate  # On macOS/Linux
# .venv\Scripts\activate    # On Windows

# Install pre-commit package (if not already installed)
pip install pre-commit

# Install the git hook scripts
pre-commit install
```

### What Pre-commit Does

Our pre-commit configuration (`.pre-commit-config.yaml`) automatically:

- **Code Formatting**: Runs `black` to format Python code
- **Import Sorting**: Runs `isort` to organize imports
- **Linting**: Runs `flake8` for code quality checks
- **Type Checking**: Runs `mypy` for static type analysis
- **Python Security**: Runs `bandit` for security vulnerability scanning
- **Dockerfile Linting**: Runs `hadolint` to check Dockerfile best practices
- **Secrets Detection**: Runs `detect-secrets` and `gitleaks` to prevent credential leaks
- **Debug Guards**: Fails on `print`/`pdb` style debug statements
- **File Hygiene**: Trailing whitespace, end-of-file, mixed line endings
- **Config Validation**: Checks syntax for YAML/JSON/TOML files
- **Merge Conflict Detection**: Prevents committing unresolved conflicts
- **Large File Prevention**: Blocks files larger than 2 MB
- **Code Metrics Gate**: Fails if any file is **bad** for cyclomatic, cognitive, or MI

### Running Pre-commit Manually

```bash
# Run on all files
pre-commit run --all-files

# Run on staged files only
pre-commit run

# Update pre-commit hooks to latest versions
pre-commit autoupdate

# Skip pre-commit for emergency commits (not recommended - violates project rules)
# Note: User rules prohibit --no-verify flag
git commit -m "your message"  # Always runs pre-commit hooks
```

### Code Complexity Checks

Use the code metrics script to measure cyclomatic complexity, cognitive
complexity, and maintainability index for `pipeline`, `utils`, and `ui`:

```bash
# Activate virtual environment
source .venv/bin/activate

# Install metrics-only dependencies
pip install -r requirements.metrics.txt

# JS/TS cognitive complexity requires Node.js 22 + frontend deps
cd ui/frontend && npm ci && cd -

# Run the metrics script
python scripts/quality/code_metrics.py --fail-on-bad
```

If frontend dependencies are missing, you can skip JS/TS cognitive complexity:

```bash
python scripts/quality/code_metrics.py --skip-js-cognitive
```

Note: CI installs Node.js and frontend dependencies so JS/TS metrics run there.

## 📚 Documentation

The end-user documentation lives in `docs/` and is read in two places: on GitHub, and in the application's docs viewer, which serves the same files. Every link must work in both.

- **Link relative to the markdown file, as GitHub renders it.** Another page is `pipeline-configuration.md` or `../overview/terms.md#content-policy`; an image is `../images/search-guide/filters-crop.png`; a file elsewhere in the repository is `../../scripts/custom/apply_branding.sh`. The viewer resolves these against the page it is showing (`ui/frontend/src/utils/docLinks.ts`).
- **Never link to an application route** such as `/terms` or `/?tab=docs`, never root a path at `/docs/`, and **never pin a URL to a release tag** (`.../blob/v1.6.2/...`). Those work in one viewer and break in the other, or go stale as soon as the next release is cut.
- The frontend test `docsLinksConvention.test.ts` checks every link in `docs/` for these rules and for a target that exists, so a broken link fails `npm test`.
- New pages go in `docs/docs.json`, which is the sidebar.

## 🤖 CLAUDE.md (AI Assistant Context)

The project includes a [`CLAUDE.md`](CLAUDE.md) file at the repository root that provides project context to AI coding assistants (Claude Code, Cursor, etc.). This file contains architecture overview, build/test/deploy commands, project rules, security protocols, code patterns, and non-obvious gotchas.

### Keeping CLAUDE.md Current

When making significant changes to the project — new subsystems, changed commands, new conventions, or architectural shifts — update `CLAUDE.md` to reflect them. The file should stay concise and actionable; it is not a replacement for full documentation but a quick-reference for AI assistants working on the codebase.

### Auditing with the CLAUDE.md Improver

You can audit and improve the `CLAUDE.md` using the [CLAUDE.md Improver skill](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/claude-md-management/skills/claude-md-improver) in Claude Code. It evaluates the file across six dimensions (commands/workflows, architecture clarity, non-obvious patterns, conciseness, currency, actionability) and proposes targeted updates:

```bash
# In Claude Code, run:
/claude-md-improver
```

The skill will discover all CLAUDE.md files in the repo, score them, produce a quality report, and suggest improvements for review before applying changes.

## 🔒 Security

Security is a critical part of our development process. See [SECURITY.md](SECURITY.md) for full details.

### Security Scanning in Pre-commit

Pre-commit hooks run the following security checks on every commit:

- **Bandit**: Python static application security testing (SAST)
- **Hadolint**: Dockerfile security and best practice linting
- **detect-secrets**: Prevents accidental credential commits
- **Gitleaks**: Enhanced secret detection with regex patterns

### Security Scanning in CI

The GitHub Actions CI pipeline includes dedicated security jobs:

- **pip-audit**: Python dependency vulnerability scanning
- **npm audit**: JavaScript dependency vulnerability scanning
- **Bandit SAST**: Comprehensive Python security analysis with JSON reports
- **Hadolint**: Dockerfile linting for all Dockerfiles
- **Gitleaks**: Repository-wide secret scanning
- **Trivy**: Container image vulnerability scanning, for the API and web images and the six service images in `docker/`
- **CodeQL**: GitHub's code analysis of the Python code, the JavaScript and TypeScript code and the workflows. It follows data from where it enters to where it is used, across functions and files
- **zizmor**: Security checks of the GitHub Actions workflows themselves

Which of these fail the build today, and how the actions and scanners are pinned, is in [SECURITY.md](SECURITY.md#which-checks-block-a-merge). A new action goes in pinned to a full commit, with its version in a comment.

### Frontend Security

The frontend uses ESLint security plugins:

- **eslint-plugin-security**: Detects potential security issues in JavaScript/TypeScript
- **eslint-plugin-sonarjs**: Code quality rules that catch security anti-patterns

### Dependency Management

Dependabot is configured to automatically create PRs for:

- Python dependency updates (pip)
- JavaScript dependency updates (npm)
- Docker base image updates
- GitHub Actions version updates

### Reporting Security Issues

If you discover a security vulnerability, please report it responsibly. See [SECURITY.md](SECURITY.md) for our security policy and reporting instructions.

## 🛠️ Making Changes

### Development Workflow

1. **Create a feature branch:**
   ```bash
   git checkout -b feat/your-feature-name
   ```

2. **Make your changes:**
   - Write code following our [Code Style](#code-style)
   - Add tests for new functionality
   - Update documentation as needed

3. **Test your changes:**
   - Run the Docker-based test commands in [Testing](#testing)

4. **Commit your changes** (see [Commit Guidelines](#commit-guidelines))

5. **Push and create a PR against `main`:**
   ```bash
   git push origin feat/your-feature-name
   gh pr create --base main
   ```
   CI runs only for PRs to `main` (or a `release-X.Y` patch branch), so never
   stack a PR on another feature branch.

Keep PRs small, so `main` stays releasable. A feature that is not finished can
be merged switched off, behind a setting with an off switch; never use a
setting to hide a bug fix. If a merged PR breaks `main`, revert it with a PR
first and fix it in a new one.

### Types of Contributions

- **Bug Fixes**: Fix existing issues
- **Features**: Add new functionality
- **Documentation**: Improve docs, examples, or comments
- **Tests**: Add or improve test coverage
- **Performance**: Optimize existing code
- **Refactoring**: Improve code structure without changing functionality

## 📝 Commit Guidelines

We use [Conventional Commits](https://www.conventionalcommits.org/) format:

### Commit Format

```
<type>(<scope>): <description>

[optional body]

[optional footer(s)]
```

### Commit Types

- **feat:** New features
- **fix:** Bug fixes
- **docs:** Documentation changes
- **style:** Code style changes (formatting, etc.)
- **refactor:** Code refactoring
- **test:** Adding or modifying tests
- **chore:** Build process or auxiliary tool changes
- **perf:** Performance improvements
- **ci:** CI/CD pipeline changes
- **build:** Build system or dependencies

### Examples

```bash
feat: add language detection to parse pipeline
fix: resolve PDF parsing error for large documents
docs: update README with metadata preparation examples
test: add unit tests for summarization module
chore: update dependencies to latest versions
```

### Commit Best Practices

- Keep commits atomic (one logical change per commit)
- Write clear, descriptive commit messages
- Reference issues when applicable: `fixes #123`
- Use imperative mood: "add feature" not "added feature"

## 🧪 Testing

### Run Tests (Docker)

```bash
# Start services (required for integration and UI tests)
docker compose up -d

# Run unit tests (fast)
docker compose exec pipeline pytest tests/unit/ -v

# Run frontend unit tests (React, with Vitest)
docker compose exec -e CI=true ui npm test

# Run integration tests (requires API + UI containers)
# The ingest a document, and run a webbrowser to test end-to-end behavior
# Note: This can be slow in docker, see also ./tests/integration/run_integration_host_pipeline.sh for
# and example of running on host. You may need to tune this for your environment.
API_BASE_URL=http://api:8000 UI_BASE_URL=http://ui:3000 \
  docker compose exec pipeline pytest tests/integration/ -v -s

# Run all tests (pipeline container)
docker compose exec pipeline pytest -v
```
> The translation integration tests (`tests/integration/test_translation_integration.py`) send real text to a real translation service. In CI they use the LLM translation provider on the project's Azure Foundry, because Google's free translate page refuses GitHub's runners. A failure fails the release's integration tests. Run them locally when you change translation.


For additional test details, see `tests/README.md`.

### Manual Verification (UI)

When changes affect parsing, chunking, or rendering, validate in the UI:

1. Re-index a document and open it in the UI.
2. Search for a query that returns figures/tables.
3. Confirm images, tables, and inline references render in the right order.

## 🔎 Evaluation

Evaluation scripts call live LLMs and the running API. Expect latency and
token costs.

### Search Evaluation

```bash
# Generate a small synthetic dataset
docker compose exec pipeline \
  python tests/evaluation/search/generate_search_tests.py --num-queries 5

# Run evaluation (default model from env)
docker compose exec pipeline python tests/evaluation/search/evaluate.py

# Specify embedding model and rerank
docker compose exec pipeline \
  python tests/evaluation/search/evaluate.py --model e5_large --rerank
```

### TOC Classification Evaluation

```bash
# LLM-judge TOC hierarchy for multiple documents
docker compose exec pipeline \
  python tests/evaluation/toc_classification/test_toc_hierarchy.py --records 5

# Evaluate a specific document (optionally reparse)
docker compose exec pipeline \
  python tests/evaluation/toc_classification/predict_one_toc_all.py --file-id <file_id> --data-source uneg

# Bulk tag prediction from a CSV file
docker compose exec pipeline \
  python tests/evaluation/toc_classification/predict_toc_tags.py <input_csv> <output_csv>
```

## ⚡ Performance Tests

Performance scripts live in `scripts/performance/` and expect the Docker stack
to be running.

```bash
# Quick API latency check across model combos
docker compose exec pipeline \
  python scripts/performance/verify_search_performance.py

# Qdrant hybrid query diagnostics
docker compose exec -e QDRANT_HOST=http://qdrant:6333 pipeline \
  python scripts/performance/verify_qdrant_performance.py
```

### Search stress test

`scripts/performance/search-stress-test.py` fires randomised queries at the
`/api/search` endpoint and prints results asynchronously as they arrive.

```bash
# Against a remote deployment (e.g. production)
python scripts/performance/search-stress-test.py \
  --base-url https://evidencelab.ai \
  --api-key "$API_KEY" \
  --data-source "UN Humanitarian Evaluation Reports" \
  --model-combo "Huggingface" \
  --total-requests 20 --pause 1

# Against local Docker stack, compare rerank on/off
docker compose exec pipeline \
  python scripts/performance/search-stress-test.py \
    --base-url http://api:8000 --search-path /search \
    --data-source uneg --run-both
```

Key options:

| Flag | Default | Description |
|------|---------|-------------|
| `--model-combo` | *(none)* | Load model + reranker from `config.json` (`Azure Foundry`, `Huggingface`) |
| `--total-requests` | 300 | Number of queries to send |
| `--pause` | 1.0 | Seconds between sends (0 = fully concurrent) |
| `--concurrency` | 50 | Max parallel requests (used when `--pause 0`) |
| `--run-both` | off | Run once with rerank, once without |
| `--rerank-model-page-size` | 10 | Candidates per rerank batch (critical for HF reranker) |
| `--output-json` | *(none)* | Write results to a JSON file |

## ✅ GitHub Actions (CI)

The CI workflow is `.github/workflows/ci.yml`. What runs depends on why it runs.

**Every pull request** to `main` (or to a `release-X.Y` patch branch) runs the
quick checks, in about ten minutes. Each one blocks the merge when it fails:

- **code-quality**: the pre-commit hooks (formatting, linting, type checks, code complexity, Bandit, Gitleaks, Hadolint, detect-secrets).
- **security-scan**: dependency audits (pip-audit of every requirements file, npm audit of the web app and the Heatmapper app, failing on high and critical), Bandit, Hadolint, Gitleaks, and zizmor on the workflows, which fails on any finding.
- **codeql** (python, javascript-typescript, actions): GitHub's code analysis. A finding scored 7.0 or more (high or critical) fails it, wherever it is in the code and not only on the changed lines. Every finding is listed in the job's log. The only exceptions are the three lines that check a key made in Admin > API Keys, which the owner accepted (SECURITY.md, `codeql` job). Fix a new finding in the code: never add to `ACCEPTED` in `scripts/ci/codeql_gate.py` without the owner's decision.
- **container-scan**: Trivy on the production web image, always. Trivy on the API image only when the pull request changes what goes into it (the Dockerfile, the requirements files, the Heatmapper app's packages or `ci.yml`), because building and scanning it takes about 13 minutes.
- **service-images** (caddy, embedding, mailpit, postgres, qdrant, redis): Hadolint on each service image's Dockerfile, always. Each image is built and scanned with Trivy only when the pull request changes its folder in `docker/` or `ci.yml`.
- **tests**: the Python unit tests (`pytest tests/unit/`).
- **ui-tests**: the React unit tests (Vitest), lint and the production build. TypeScript 7 does the type check in the build (`tsc`, from the package named `@typescript/native`). The lint tools still need TypeScript 6, so the package named `typescript` is Microsoft's `@typescript/typescript6`, whose command is `tsc6`. Keep both until typescript-eslint and eslint-plugin-sonarjs accept TypeScript 7.
- **terraform** (aws, azure, gcp), **docs-check** and the image builds from Publish images: **build (amd64)** and **build (arm64)** for the Python image, and **build embedding** and **build qdrant** for both platforms.

**A merge to `main`** runs the same checks again, except container-scan and
service-images, which its pull request ran. The commit's image is published only
when this run passes, so a failed run publishes nothing.

**A release** runs everything above plus the big tests, and the release is
published only when they pass (see [Release Process](#release-process)). A
release is a `vX.Y.Z-rc.N` tag or a push to a `release-X.Y` patch branch. The
big tests are:

- **integration-tests**: the full Docker Compose stack, a document processed end to end, and the integration tests, about 30 minutes.
- **container-scan** of both images in full, and **service-images** for all six service images.
- **sbom**: the release's list of every third-party dependency.
- **Demo E2E** (`.github/workflows/demo-e2e.yml`): the demo set up and run end to end with two model providers, about 30 minutes. You can also start it by hand (Actions → Demo E2E → Run workflow).

**Every day at 05:00 UTC**, and by hand from Actions → CI → Run workflow,
code-quality, security-scan, codeql, the full container-scan and service-images run on `main`. A new
advisory against code that hasn't changed fails the run and opens an issue
assigned to the repository's owner. The next passing scan closes it.

The integration tests and Demo E2E need API keys, set as GitHub Actions
secrets (`HUGGINGFACE_API_KEY`, `AZURE_FOUNDRY_KEY` and others). Pull requests
don't run them, so pull requests from forks and from Dependabot need no
secrets.

Jobs that read a secret run in the `ENV1` environment, so the secrets they
need belong there, not at repository level.

**Changing a workflow.** zizmor checks every file in `.github/` and fails on
any finding. Run it before you push:

```bash
GH_TOKEN=$(gh auth token) uvx zizmor@1.33.1 --persona auditor .github/
```

What it most often finds, and the fix:

- A checkout that keeps the GitHub token: add `persist-credentials: false`.
- A cache: don't add one. Packages are downloaded fresh in every run, so a pull request can't plant something a release then uses.
- A permission without a reason: add a comment saying what the job uses it for. A workflow grants nothing (`permissions: {}`), and each job asks for what it needs.
- A secret read outside an environment: add `environment: ENV1` to the job.
- `${{ ... }}` inside a `run:` script: pass the value through `env:` and use the variable.
- A job without a name: add `name:` with the check's current name, since required checks are matched by name.

zizmor can't be told to ignore a finding here: `tests/unit/test_ci_scanners_block.py`
fails on a `zizmor.yml` file or an ignore comment.

**Publish images** (`.github/workflows/publish-images.yml`) builds the Python
image on every PR without publishing it, publishes it on every merge to
`main` once that commit's CI run has passed, and adds a release's names to it
once the release's tests have passed.

If CI failed on `main`, the Publish images run's **publish** job fails too and
says why. Fix the problem in a new PR. If the cause was outside the code, such
as a service being down, re-run CI's failed jobs, then re-run all the jobs of
the Publish images run. When two PRs merge within a few minutes, the second
merge cancels the first commit's CI, so only the second commit's image is
published.

### Dependabot

Dependabot (`.github/dependabot.yml`) opens weekly PRs against `main` for the
items below. It also opens a PR as soon as an advisory is published against a
pinned dependency (Dependabot security updates). Its PRs run the quick checks
like any other PR. The big tests run for the next release.

- Python dependencies (`requirements.txt`, `ui/backend/requirements.txt`, `notebooks/requirements.txt`)
- npm dependencies (`ui/frontend/package.json`, the Heatmapper app and the UX review tool)
- Docker base images
- GitHub Actions versions

## 🔍 Pull Request Process

### Before Submitting

1. **Update your branch:**
   ```bash
   git fetch upstream
   git rebase upstream/main
   ```

2. **Run all checks:**
   - Run the Docker-based test commands in [Testing](#testing)

3. **Update documentation** if needed

### PR Guidelines

- **Title**: Use conventional commit format
- **Description**: Clearly explain what and why
- **Link Issues**: Reference related issues
- **Screenshots**: Include for UI changes
- **Changelog**: Add your change to `## [Unreleased]` at the top of
  `CHANGELOG.md`, in the format under [Changelog format](#changelog-format)
- **Breaking Changes**: Anything people already running Evidence Lab must do
  or check when they upgrade goes under the `**Breaking changes**` heading of
  the `### Upgrade Notes` in `## [Unreleased]`, as well as in the PR

### PR Template

```markdown
## Description
Brief description of changes

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Documentation update
- [ ] Performance improvement
- [ ] Other: ___

## Testing
- [ ] Tests pass locally
- [ ] New tests added for new functionality
- [ ] Manual testing completed

## Checklist
- [ ] Code follows project style guidelines
- [ ] Self-review of code completed
- [ ] Documentation updated
- [ ] No breaking changes (or clearly documented)
```

### Review Process

1. **Automated Checks**: CI/CD pipeline runs tests and linting
2. **Peer Review**: At least one maintainer reviews the code
3. **Feedback**: Address any requested changes
4. **Approval**: Maintainer approves and merges

## 🐛 Issue Guidelines

### Before Creating an Issue

1. **Search existing issues** to avoid duplicates
2. **Check documentation** for common solutions
3. **Test with latest version**

### Bug Reports

Include:
- **Environment**: OS, Python version, package versions
- **Steps to reproduce** the issue
- **Expected behavior**
- **Actual behavior**
- **Error messages** (full stack trace)
- **Minimal code example**
- **Sample metadata file** (if related to parsing/summarization)

### Feature Requests

Include:
- **Clear description** of the feature
- **Use case** and motivation
- **Proposed solution** (if you have one)
- **Alternatives considered**

## 🎨 Code Style

### Python Style Guide

- **Formatter**: Black (line length: 88 characters)
- **Import Sorting**: isort (Black-compatible profile)
- **Linting**: flake8 with extensions for complexity and security
- **Type Checking**: mypy (Optional checking enforced; scripts/ and alembic/ excluded)
- **Type Hints**: Use type hints for function signatures
- **Docstrings**: Google style docstrings

### Code Quality Requirements

1. **Type Hints**: All functions must have type hints
2. **Docstrings**: All public functions and classes must have docstrings
3. **Test Coverage**: Minimum 90% test coverage for new code
4. **Security**: No security vulnerabilities (checked by Bandit)
5. **Complexity**: Keep cyclomatic complexity under 10

### Code Quality Commands

```bash
# Activate virtual environment
source .venv/bin/activate

# Format code
black pipeline/ tests/
isort pipeline/ tests/

# Check code quality
flake8 pipeline/ tests/
mypy --ignore-missing-imports pipeline/
```

## 🚀 Adding New Features

### Process

1. **New Pipeline Scripts**: Add new pipeline components in the `pipeline/` directory
2. **Include proper type hints and documentation** for all functions
3. **Add corresponding tests** in `tests/`
4. **Update the README** with documentation for your feature
5. **Update metadata columns** if your feature adds new data to the Excel file

### Extending the Pipeline

New pipeline stages should:
- Read from and write to the metadata Excel file
- Follow the existing pattern of parse → summarize → stats
- Include error handling and logging
- Support command-line arguments for flexibility

## 🔄 Release Process

Evidence Lab is developed on one branch, `main`. Every change reaches it by
pull request, and a release is a **tag** on a tested commit of `main`: there are
no release candidate or release branches to create, merge or retarget. The
version is the tag and its `CHANGELOG.md` entry; there is no version file.

### How a change becomes a release

```
feature/fix branch ──PR + CI──► main ──► image sha-<commit>, and main (moves)
                                           │
          tag vX.Y.Z-rc.N on a commit ─────┤──► the same image, also X.Y.Z-rc.N
                                           │
          tag vX.Y.Z on the same commit ───┘──► the same image, also X.Y.Z, X.Y
                                                 and latest; GitHub release
```

| Branch or tag | What it is |
|---|---|
| `main` | Where all work lands, by PR, with CI passing first. Kept releasable. |
| `feat/*`, `fix/*`, etc. | Short-lived branches for one change each. |
| `vX.Y.Z-rc.N` | A release candidate: a commit of `main` picked for testing before release. |
| `vX.Y.Z` | A release, on the same commit as its last candidate. |
| `release-X.Y` | Only for a patch to an older release once `main` has moved on (below). |

The Python image is **built once**, when a commit merges to `main`, and never
rebuilt. A tag adds names to that commit's image, so a release runs exactly
the image that was tested, with the same digest under every name.

| Docker tag | Meaning |
|---|---|
| `main` | The newest commit of `main`. Moves with every merge, once its CI run has passed. |
| `sha-<commit>` | The image of one commit (its first 7 characters). Never moves. |
| `X.Y.Z-rc.N` | A release candidate. |
| `X.Y.Z` | A release. |
| `X.Y` | The newest release of that minor line. |
| `latest` | The newest release. |

### Testing before a release

1. **Every PR:** the quick checks must pass before merging (required checks).
2. **Every merge to `main`:** once the commit's CI run on `main` has passed,
   the image is published as `main` and `sha-<commit>`, with the Qdrant and embedding server images under the same
   names. A deployment that follows `main`, such as a dev or staging
   site, picks it up and shows how the merged PRs work together.
3. **Release candidate:** tag a commit of `main` as `vX.Y.Z-rc.N`. The tag
   starts the release's big tests: the integration tests, the full image
   scans, the SBOM and Demo E2E. The candidate's name is added to the image
   only when they all pass. Deployments that test with real users and data
   pin `X.Y.Z-rc.N`. Anything merged after the tag is not in the candidate. If
   the tests or the people testing find a problem, fix (or revert) it on
   `main` by PR and tag the next candidate, `rc.N+1`, on the new commit.
4. **Release:** tag the **same commit** as the candidate that passed `vX.Y.Z`.
   Its tests have already run, so the release tag only checks that they
   passed.

### Cutting a release

1. **Merge the changelog entry first.** Open a PR to `main`, titled
   `docs: add vX.Y.Z changelog entry`. In it, rename `## [Unreleased]` to
   `## [X.Y.Z] - YYYY-MM-DD`, dated the day you merge it, write the opening
   paragraph, and put a new, empty `## [Unreleased]` with its opening paragraph
   above it (format below). The release is tagged on the candidate's own
   commit, so the entry has to be in the candidate: the Publish images
   workflow refuses a candidate or release tag whose commit has no entry for
   that version, or whose `## [Unreleased]` still lists changes, since those
   are in the release too. If a later candidate brings fixes, move their lines
   into the entry in the same way before tagging it.

2. **Tag the candidate** on the merged commit, once its Publish images run has
   succeeded (that run waits for the commit's CI run on `main` to pass, then
   publishes `sha-<commit>`):
   ```bash
   git fetch origin
   git tag -a v1.2.0-rc.1 -m "Release candidate 1 for v1.2.0" origin/main
   git push origin v1.2.0-rc.1
   ```
   Pushing the tag starts the release's tests: a CI run with the integration
   tests, the full image scans and the SBOM, and a Demo E2E run, each about
   30 minutes. The tag's Publish images run waits for both (up to two and a
   half hours) and then adds `1.2.0-rc.1` to that commit's image on Docker Hub
   (`astrobagel/evidencelab`) and GHCR (`ghcr.io/dividor/evidencelab`)
   (`release_tags.py check-tested`). If either run fails, nothing is
   published and the Publish images run fails too. A tag on a commit with no
   published image also fails with nothing published. Watch the runs with:
   ```bash
   gh run list --branch v1.2.0-rc.1
   ```
   If a run failed only because an external service was down, re-run its
   failed jobs, and when it passes re-run the Publish images run's failed
   jobs. Otherwise fix the problem on `main` and tag `rc.2`. Deploy
   `1.2.0-rc.1` and test it with real data.

3. **Tag the release** on the candidate's commit when testing passes. Use an
   annotated tag: its message is the release's headline, and becomes the
   GitHub release title `Evidence Lab v1.2.0 — <headline>`:
   ```bash
   git tag -a v1.2.0 -m "<headline>" "v1.2.0-rc.1^{commit}"
   git push origin v1.2.0
   ```
   The release tag doesn't run the tests again. Its run checks that the
   candidate's CI and Demo E2E runs on the same commit passed, and refuses the
   tag if they didn't. It then adds `1.2.0`, and `1.2` and `latest` when it is the newest
   release of its line and overall, then publishes the GitHub release with the
   changelog entry, verbatim, as its notes. Check that it succeeded and that
   every name has the same digest as the commit's image:
   ```bash
   gh run list --workflow "Publish images" --branch v1.2.0
   docker buildx imagetools inspect astrobagel/evidencelab:1.2.0
   docker buildx imagetools inspect ghcr.io/dividor/evidencelab:1.2.0
   ```
   If a run fails at "Log in to Docker Hub", the `DOCKERHUB_TOKEN` secret in
   the `dockerhub` environment has expired or been revoked: create a new Docker
   Hub personal access token (Read & Write) for `astrobagel`, store it with
   `gh secret set DOCKERHUB_TOKEN --env dockerhub`, and re-run the failed jobs.

   Each image's overview page on Docker Hub comes from a file here:
   [`docker/README.md`](docker/README.md) for `evidencelab` (screenshot, tags,
   quick start), [`docker/README.qdrant.md`](docker/README.qdrant.md) for
   `evidencelab-qdrant` and [`docker/README.embedding.md`](docker/README.embedding.md)
   for `evidencelab-embedding`. They are not synced automatically, because
   that needs a token with delete rights. If a file changed in this release,
   paste its raw text (the Raw button on GitHub, not the rendered page) into
   that repository's overview on Docker Hub, and keep the two identical. The
   main overview's screenshot loads from `main`.

There is nothing else to do: no branch to create, no PRs to retarget and no
Dependabot setting to change. The next release starts from `main` as it is.

### Patch releases for an older version

Normally a fix is released from `main` like anything else. Only when an older
release needs a fix and `main` already holds changes that are not ready, make
a short-lived patch branch from the release tag:

```bash
git checkout -b release-1.2 v1.2.0
git push -u origin release-1.2
```

Open a PR against `release-1.2` with only the fix (cherry-picked from `main`)
and the `CHANGELOG.md` entry for `1.2.1`. Every push to `release-1.2` runs the
release's tests (the integration tests, the full image scans, the SBOM and
Demo E2E), and publishes `release-1.2` and `sha-<commit>` once its CI run has
passed. Tag the
merged commit as above (`v1.2.1`, optionally after `v1.2.1-rc.1`) once they
have passed; the tag's run checks them. The patch moves `1.2`, and moves
`latest` only if it is the newest release overall. The fix must reach `main`
by its own PR.

### Changelog format

`CHANGELOG.md` is the release notes. At the top, `## [Unreleased]` lists what
has merged to `main` since the last release: each PR adds its own lines there,
in the same format as a release entry, so nothing is left out of the next
release's notes. Below it, each release is one entry, newest first:

- `## [X.Y.Z] - YYYY-MM-DD`, followed by one paragraph saying what the
  release is about.
- `###` sections by theme, in the order users meet them (for example Brief,
  Search, Map, Admin, Auth & UI fixes, Deployment & CI). Each bullet is one
  change in the past tense and ends with its PR number: `(#123)`. Dependency
  bumps are one bullet listing package, version and PR.
- `### Upgrade Notes` last. It starts with `**Breaking changes: check these
  before you upgrade.**`: anything that stops working, needs a setting, a
  command or a decision from people already running Evidence Lab, or briefly
  takes the site down. Then `**Other changes you may notice**`, and then
  `**Migrations, settings and dependencies**`: new migrations (they apply
  automatically on deploy), new or changed `config.json` keys and new
  environment variables. Leave out a heading with nothing under it.

### Release Checklist

1. `CHANGELOG.md` entry for the version merged to `main`, in the format above
2. The commit's CI run on `main` is green and its Publish images run succeeded
3. Candidate `vX.Y.Z-rc.N` tagged, and its release tests passed: the CI run
   (integration tests, full image scans, SBOM) and the Demo E2E run on the
   tag, and its Publish images run added `X.Y.Z-rc.N`. Re-run a job that failed
   only on an external service
4. The production images build. Every PR builds and scans the web image
   (`ui/frontend/Dockerfile.prod`, the build #435 broke), PRs that change the
   API image's inputs build `Dockerfile` target `runtime`, and the candidate's
   CI run builds both. Rebuild locally only for a deployment with its own
   branding or `config.json`: `docker compose -f docker-compose.prod.yml build ui`
5. The candidate tested on a deployment with real data
6. Release `vX.Y.Z` tagged, annotated with the headline, on the candidate's commit
7. **Publish images** run for the tag succeeded: `X.Y.Z` (and `X.Y`, `latest`)
   have the same digest as `sha-<commit>` and list `linux/amd64` and
   `linux/arm64` on Docker Hub and GHCR, for `evidencelab`,
   `evidencelab-qdrant` and `evidencelab-embedding`, and the GitHub Release is
   published

## 📞 Getting Help

- **Documentation**: Check the README and code comments
- **Issues**: Create a GitHub issue for bugs or feature requests
- **Discussions**: Use GitHub Discussions for questions
- **UNEG Resources**: Consult [UNEG Evaluation Reports](https://www.unevaluation.org/)

## 🙏 Recognition

Contributors will be recognized in:
- GitHub contributors list
- Release notes for significant contributions
- Project acknowledgments

Thank you for contributing to Evidence Lab! 🎉
