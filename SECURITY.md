# Security Policy

This document outlines the security measures, scanning tools, and best practices implemented in the EvidenceLab AI project.

## Table of Contents

- [Reporting Security Vulnerabilities](#reporting-security-vulnerabilities)
- [Security Architecture](#security-architecture)
- [Automated Security Scanning](#automated-security-scanning)
- [Software Bill of Materials (SBOM)](#sbom-job)
- [When a new advisory is published](#when-a-new-advisory-is-published)
- [What the scans don't cover](#what-the-scans-dont-cover)
- [Dependency Management](#dependency-management)
- [Code Security Measures](#code-security-measures)
- [Container Security](#container-security)
- [API Security](#api-security)
- [Development Security Practices](#development-security-practices)
- [OWASP ASVS L2 Compliance](#owasp-asvs-l2-compliance)

## Reporting Security Vulnerabilities

If you discover a security vulnerability in this project, please report it responsibly:

1. **Do NOT** create a public GitHub issue for security vulnerabilities
2. Email [evidencelab@astrobagel.com](mailto:evidencelab@astrobagel.com) directly with details of the vulnerability
3. Include steps to reproduce the issue
4. Allow reasonable time for the issue to be addressed before public disclosure

We aim to acknowledge security reports within 48 hours and provide a fix timeline within 7 days.

## Security Architecture

### Defense in Depth

The project implements multiple layers of security:

1. **Pre-commit Hooks**: Catch issues before code enters the repository
2. **CI/CD Security Scans**: Automated checks on every push and PR
3. **Dependency Monitoring**: Automated alerts for vulnerable dependencies
4. **Container Scanning**: Vulnerability checks on Docker images
5. **Runtime Protections**: Input validation, CORS restrictions, rate limiting
6. **Request Size Limits**: Body size enforcement at the middleware layer
7. **Error Sanitisation**: Internal details stripped from production responses
8. **Structured Logging**: JSON-formatted audit trail for SIEM ingestion

## Automated Security Scanning

### Pre-commit Hooks

Security-focused pre-commit hooks run on every commit:

| Tool | Purpose | Configuration |
|------|---------|---------------|
| **Bandit** | Python SAST - detects security issues like SQL injection, hardcoded passwords, unsafe deserialization. Runs at MEDIUM+HIGH severity (`-ll`); four checks skipped with documented justifications (B310, B608, B104, B615 — see `.pre-commit-config.yaml`). | `.pre-commit-config.yaml` |
| **Hadolint** | Dockerfile linting - checks for security misconfigurations | `.pre-commit-config.yaml` |
| **detect-secrets** | Prevents accidental credential commits | `.secrets.baseline` |
| **Gitleaks** | Enhanced secret detection with comprehensive regex patterns | `.pre-commit-config.yaml` |

### CI/CD Security Jobs

The GitHub Actions workflow includes dedicated security jobs:

#### `security-scan` Job

| Check | Tool | Description |
|-------|------|-------------|
| Python Dependencies | pip-audit | Scans every requirements file in the repository for known advisories, through `scripts/ci/pip_audit_gate.py`. A high or critical advisory fails the build |
| JavaScript Dependencies | npm audit | Checks the installed packages in `package-lock.json`, dev dependencies included, for known advisories |
| Python SAST | Bandit | Static analysis for security issues (JSON report artifact) |
| Dockerfile Linting | Hadolint | Checks the three application Dockerfiles (`Dockerfile`, `ui/frontend/Dockerfile.prod`, `ui/frontend/Dockerfile`) for security best practices. The `service-images` job checks the six in `docker/` |
| Secret Scanning | Gitleaks | Scans entire repository for exposed secrets |
| Workflow Security | zizmor | Checks the GitHub Actions workflows in `.github/` with every audit on (the auditor persona): tokens left in checkouts, caches a pull request could poison, untrusted text run as shell, write permissions a job doesn't need, secrets outside an environment, and actions with known vulnerabilities |

#### Which checks block a merge

| Check | Blocks a merge? |
|-------|-----------------|
| Pre-commit hooks in `code-quality` (Bandit, Gitleaks, Hadolint, detect-secrets) | Yes |
| Gitleaks in `security-scan` | Yes |
| Bandit in `security-scan`, medium and high severity, every check on, in `pipeline/`, `ui/backend/`, `mcp_server/`, `a2a_server/` and `scripts/` | Yes |
| Trivy on the UI image in `container-scan`, high and critical | Yes |
| pip-audit in `security-scan`, high and critical, plus any advisory whose rating can't be found, in every requirements file (the embedding server's with `--strict`, so a package it can't look up fails too) | Yes |
| Hadolint in `security-scan`, every Dockerfile, every level down to info | Yes |
| npm audit of the web app in `security-scan`, high and critical, dev dependencies included | Yes |
| npm audit of the Heatmapper app in `security-scan`, high and critical | Yes |
| Trivy on the API image in `container-scan`, high and critical that have a fixed version | Yes, when the pull request changes what goes into the image; every release and the daily scan always scan it |
| Hadolint and Trivy on each service image in `service-images` (Caddy, Postgres, Qdrant, the embedding server, Redis, Mailpit), high and critical that have a fixed version | Yes. Hadolint on every run; Trivy when the pull request changes that image's folder in `docker/`, and on every release and daily scan |
| zizmor in `security-scan`, any finding at any severity | Yes |
| CodeQL in `codeql`, high and critical (a security-severity score of 7.0 or more), for the Python code, the JavaScript and TypeScript code and the workflows | Yes |

The web app's npm audit fails on a high or critical advisory, dev dependencies included, the same level as the other scanners. It finds nothing at any severity today. It only reported until December 2026: Create React App (`react-scripts`), the build tool then, is no longer maintained and had advisories with no fixed version. The web app now builds with Vite and tests with Vitest.

The Python check runs pip-audit through `scripts/ci/pip_audit_gate.py`, because pip-audit fails on every advisory and can't filter by severity. The gate looks up GitHub's rating of each advisory in the OSV database (osv.dev) and lists every advisory in the log. It fails on high and critical ones. It also fails when it can't find an advisory's rating, because an unrated advisory could be critical, and when pip-audit fails for any other reason. Until December 2026 CI failed on every advisory. From 22 December 2026 a moderate one in Pillow, which had no fixed version yet, failed every pull request and every daily scan.

The API image scan skips findings that Debian has not fixed yet, because nothing in this repository can clear them. The service image scans skip the findings their upstream images have no fix for, for the same reason. The log still lists them, and the daily run fails as soon as a fix is published.

Bandit skips no check and no file. The pre-commit hook also ignores `# nosec` comments, so a finding must be fixed in the code or the build fails. Until December 2026 Bandit skipped four checks, left out `tests/` and `alembic/`, and failed CI only on high severity. The medium findings sat in a report that nobody had to read.

`tests/unit/test_ci_scanners_block.py` fails if a scanner that blocks goes back to only reporting (`|| true`, `continue-on-error`, `--exit-zero` or an exit code of 0), or if a Dockerfile is added that Hadolint doesn't check. `tests/unit/test_service_images.py` fails if a Dockerfile's base image isn't pinned by digest, if a compose file runs an image that isn't built from this repository or published by it, or if a cloud deployment runs an image that isn't published. Until December 2026 pip-audit, Hadolint, the API image scan and the web app's npm audit only reported, and their findings built up unread for months.

#### `codeql` Job

CodeQL is GitHub's code analysis. Bandit and ESLint check one line at a time for known dangerous patterns. CodeQL follows data from where it enters (a request, a file, an environment variable) to where it is used (a database query, a file path, a command, a web page), across functions and files. It runs three times, once for each language: `python`, `javascript-typescript` and `actions` (the workflows themselves). It uses the `security-extended` queries, which find more than the default set.

A pull request is checked in full, not only on its changed lines. CodeQL's default on a pull request is to report only on the changed lines, so from 6 to 16 December 2026 pull requests passed while the same check failed on `main`. The job turns that default off (`CODEQL_ACTION_DIFF_INFORMED_QUERIES: "false"`), and `tests/unit/test_ci_scanners_block.py` fails if it comes back.

CodeQL's own step passes whatever it finds. `scripts/ci/codeql_gate.py` then reads its results, lists every finding in the log with its score, file and line, and fails the job on any finding scored 7.0 or more, which GitHub calls high or critical. The results also go to the repository's Security tab, except on a pull request from a fork, whose token can't write there.

Three findings don't fail the job, and the repository's owner accepted them on 17 December 2026. They are the lines that check a key made in **Admin > API Keys** against the SHA-256 fingerprints the database holds, in `ui/backend/auth/api_key_verify.py`, `ui/backend/auth/active_auth.py` and `mcp_server/auth.py`. CodeQL treats every API key like a password, which should be stored with a slow hash. These keys are 256 random bits that Evidence Lab makes itself, so a fast hash is safe for them. A slow hash would also stop every key already issued from working, because the database holds only the fingerprints. The gate lists each accepted finding with its reason. It still fails on any other finding, on the same rule in any other line, and when an accepted line no longer matches a finding, so an exception can't outlive its code. `ACCEPTED` in `scripts/ci/codeql_gate.py` holds the list, and `tests/unit/test_ci_scanners_block.py` fails if it changes, so a new exception needs the owner's decision.

#### What a failed check stops

A failed check stops three things:

1. **The merge.** Every check marked Yes in the table above is a required check on `main`, and nobody can bypass them.
2. **The `main` image.** After a merge, CI runs again on the merged commit. The Publish images workflow waits for that run and publishes the commit's image, as `main` and `sha-<commit>`, only if it passed. Deployments that follow `main` therefore never receive a commit whose CI failed. Until December 2026 the two workflows ran side by side, and seven merges whose CI failed were published.
3. **A release.** A version tag is published only for a commit whose release CI and Demo E2E runs passed.

`tests/unit/test_ci_scanners_block.py` fails if Publish images could name an image before it has checked CI.

Two things are not stopped. A server that is updated by hand from a checkout of the code runs whatever was checked out, so check that CI passed on that commit first. An image that is already running keeps running when a later scan fails (see [When a new advisory is published](#when-a-new-advisory-is-published)).

#### Daily scan of `main`

Otherwise the scanners run only for a pull request or a release, so a new advisory against code that hasn't changed would wait for the next one. Every day at 05:00 UTC CI runs again on `main` with only the security jobs: `code-quality`, `security-scan` (zizmor included), `codeql`, `container-scan`, which scans both application images in full, and `service-images`, which builds and scans all six service images. The base images are pulled again, so their new advisories are found too. A check that would block a merge fails the run. The `scan-issue` job then opens an issue labelled `security-scan` and assigns it to the repository's owner, or adds the run to the issue already open. The next passing scan closes it. Start the same run by hand from Actions → CI → Run workflow. The unit, UI, integration and Terraform tests don't run on a schedule.

New advisories in dependencies are what Dependabot alerts are for (below). GitHub turns off a public repository's scheduled workflows after 60 days without activity, so a quiet repository needs the schedule turned on again under Actions.

#### Pinned actions and scanners

Every action in `.github/workflows/` is pinned to a full commit, with its version in a comment. A version tag can be moved to other code; a commit can't. Dependabot's `github-actions` updates move the pins. Every base image in every Dockerfile is pinned the same way, by digest, and Dependabot's `docker` updates move those pins each week. Qdrant's pin moves only between patch releases: Qdrant can't skip a minor version when it opens its data, so each minor upgrade is its own pull request with an upgrade note. The scanners are pinned too: the Python ones in `security-requirements.txt` (zizmor included), Trivy by its `version` input, CodeQL by its action's commit, and `@cyclonedx/cyclonedx-npm` in the `npx` call.

#### How the workflows protect themselves

zizmor fails the build on any of these, and `tests/unit/test_ci_scanners_block.py` checks the first two directly:

- **No checkout keeps the GitHub token.** Every `actions/checkout` sets `persist-credentials: false`, so no later step can read the token from `.git`. The UX and docs fix jobs give git the token only for their final push, after the model's step has finished (`scripts/ci/fix_pr.py`).
- **Nothing is cached between runs.** A cache written by one run is read by the next, a release's included, so a pull request that poisoned it would reach what the release builds. Every run downloads its packages fresh.
- **Each job has only the permissions it needs**, with a comment saying why. A workflow grants none by default.
- **Secrets are read only by jobs in the `ENV1` environment**: `tests`, `container-scan`, `service-images`, `integration-tests` and Demo E2E. The Docker Hub push token is in the separate `dockerhub` environment, which only `main`, `release-*` and `v*` tags may use.
- **Untrusted text is never written into a script.** Values such as a matrix entry or a branch name reach a `run:` step only through environment variables.
- **Dependabot waits 7 days after a release** before it proposes a version update (its `cooldown`), so a hijacked release is usually caught and withdrawn before it reaches a pull request. Security updates are not delayed.
- **One run at a time** per branch, pull request and event. A newer push cancels the older run. Release tag runs are never cancelled.

trivy-action needs particular care. In March 2026 its version tags were pushed to code that stole CI secrets ([GHSA-69fq-xp46-6x23](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)). Pin only to the commit of an immutable release.

#### `container-scan` Job

| Check | Tool | Description |
|-------|------|-------------|
| API Image | Trivy | Scans built Docker image for OS and application vulnerabilities (CRITICAL, HIGH severity) |
| UI Image | Trivy | Scans built Docker image for OS and application vulnerabilities (CRITICAL, HIGH severity) |

The scanned images are the ones production runs and the release workflow publishes: the `runtime` target of `Dockerfile` (API, MCP server and pipeline) and `ui/frontend/Dockerfile.prod` (nginx web interface).

When each image is scanned:

- **Every pull request** builds and scans the web image. It takes about two minutes, and it is the only pull-request build of the production web image.
- **The API image** takes about 13 minutes to build and scan. A pull request scans it only when it changes a file that decides what goes into the image: `Dockerfile`, `.dockerignore`, the requirements files, the Heatmapper app's packages or `.github/workflows/ci.yml`. `scripts/ci/image_inputs.py` holds that list, and a unit test fails if the Dockerfile installs a requirements file the list leaves out.
- **Every release** (a `vX.Y.Z-rc.N` tag or a push to a `release-X.Y` branch) and the daily scan of `main` scan both images in full.
- **A merge to `main`** doesn't run it, because its pull request already did.

#### `service-images` Job

Evidence Lab runs six services beside its own code. Each one runs Evidence Lab's own build from `docker/<name>/`, never the upstream image directly:

| Service | Built from | What the build changes |
|---------|------------|------------------------|
| Caddy (HTTPS in front of everything) | `caddy`, Alpine | Upgrades Alpine's packages. Rebuilds Caddy with a current Go and `golang.org/x/net` |
| Postgres with pgvector | `pgvector/pgvector`, Postgres 16 on Debian bookworm | Upgrades Debian's packages. Rebuilds `gosu` with a current Go |
| Qdrant (search index) | `qdrant/qdrant` | Upgrades Debian's packages. Removes the web dashboard, whose JavaScript packages carried advisories; the API is unchanged |
| Embedding server | `python:3.12-slim` | Evidence Lab's own small server (`docker/embedding/server.py`), with infinity's interface and settings. infinity can't run on the transformers releases that fix its advisories |
| Redis (development only) | `redis`, Alpine | Upgrades Alpine's packages |
| Mailpit (development only) | `axllent/mailpit` | Upgrades Alpine's packages |

Every compose file builds these images. The cloud deployments in `deploy/` run the Qdrant and embedding images that the Publish images workflow publishes next to the Python image, with the same tag.

The job lints each Dockerfile with Hadolint on every run. It builds and scans an image with Trivy on a pull request that changes the image's folder or `ci.yml`, and builds and scans all six on every release and on the daily scan. A high or critical finding that has a fixed version fails the job.

#### `sbom` Job

Software Bill of Materials (SBOM) generation for supply chain transparency:

| Component | Tool | Output |
|-----------|------|--------|
| Python dependencies | cyclonedx-bom | `sbom-python.json` (CycloneDX format) |
| JavaScript dependencies | @cyclonedx/cyclonedx-npm | `sbom-javascript.json` (CycloneDX format) |

The SBOMs are made for every release (a `vX.Y.Z-rc.N` tag or a push to a `release-X.Y` branch) and uploaded as artifacts of that CI run. They list every third-party dependency of the release, for audits and compliance.

#### CI Pipeline Execution Order

Security jobs run in a strict dependency chain, so the quick checks pass before the slower scans start:

`code-quality` → `security-scan` → `container-scan` → `tests` + `ui-tests` → `integration-tests`, with `sbom` after `security-scan` and `codeql` after `code-quality`

`service-images` also runs after `security-scan`. `integration-tests` and `sbom` run only for a release. On the daily schedule and runs started by hand, only `code-quality`, `security-scan`, `codeql`, `container-scan` and `service-images` run.

Pre-commit hooks (Bandit, Gitleaks, Hadolint, detect-secrets) also run as part of the `code-quality` job, ensuring the same checks that run locally are enforced in CI.

### Frontend Security Linting

ESLint plugins provide JavaScript/TypeScript security analysis. `npm run lint` in `ui/frontend` runs them (`eslint.config.mjs`), and the `ui-tests` job in CI fails on any error:

| Plugin | Purpose |
|--------|---------|
| eslint-plugin-security | Detects potential security issues (eval, object injection, etc.) |
| eslint-plugin-sonarjs | Code quality rules that catch security anti-patterns |

## When a new advisory is published

Say an advisory is published against a package Evidence Lab uses, in code nobody has changed.

1. **Dependabot alerts** email the repository's maintainers if the package is pinned in a requirements or package file, usually within hours. **Dependabot security updates** open the pull request that moves it, when a fixed version exists.
2. **The daily scan of `main`** (05:00 UTC) runs every scanner again on fresh builds. If the advisory is high or critical and has a fix, the run fails. GitHub emails the person who last changed the schedule in `ci.yml` about the failed run, and the `scan-issue` job opens an issue assigned to the repository's owner, which GitHub also emails. The issue stays open until a scan passes.
3. **Pull requests** stop passing too, when they run the scanner that finds it. pip-audit and both npm audits run on every pull request. The image scans run when a pull request changes what goes into that image.
4. **A release can't be published.** A release candidate tag runs every scan in full, and the final tag is published only for a commit whose CI passed.

What doesn't happen by itself:

- **A running deployment isn't updated.** The fix reaches a server only when someone deploys a new image. On a single server that means `git pull`, then `docker compose -f docker-compose.prod.yml up -d --build`. The cloud deployments take the new image at the next deploy of a new `evidencelab_version`.
- **A running deployment isn't scanned.** CI scans fresh builds of the code. A server's images are as old as its last deploy, so they can carry advisories that a fresh build no longer has. Rebuild and deploy regularly, and after every scan issue is fixed.
- **Advisories with no fixed version don't fail anything.** See below.

## What the scans don't cover

The scans block only what can be fixed. Measured on 6 December 2026, these remain:

- **Advisories with no fixed version yet.** The API and service images carry high and critical advisories in their Debian packages that Debian hasn't fixed. The scans skip them, because no build can clear them, and the CI log lists them. When Debian publishes a fix, the next daily scan fails and the fix is a rebuild. Most are in packages the services don't call (terminal, login and printing tools that come with the base system), but nobody has checked each one.
- **The Postgres image stays on Debian 12 (bookworm)**, which has more of these than Debian 13. Moving it changes the C library's text sorting, which needs every index on text rebuilt, so it is a planned upgrade of its own.
- **Medium and low advisories** don't fail anything. Their fixes arrive with Dependabot's updates and the next rebuild. The Python check lists them in the job's log, and GitHub's Dependabot alerts show them too. CodeQL's medium and low findings are listed in the job's log and the Security tab but don't fail it either.
- **No configuration scan of the Terraform files** in `deploy/` yet. Their tests check particular settings, not security settings in general. Trivy's configuration scan finds high and critical settings in the AWS template (the load balancer, outbound network rules and storage encryption), and some of them are choices about how a deployment works. It will block once those are fixed.
- **Nothing tests the running site from outside** (no dynamic scan or penetration test).
- **The server under a single-server deployment** (its operating system and Docker) is the operator's to patch. Turn on the operating system's automatic security updates, and check now and then that they are still running: an Ubuntu server's updates can stop silently.

## Dependency Management

### Dependabot Configuration

Dependabot's version updates (`.github/dependabot.yml`) open PRs for newer versions, once a week:

- **Python (pip)**: `requirements.txt`, `ui/backend/requirements.txt` and `notebooks/requirements.txt`
- **JavaScript (npm)**: `ui/frontend/package.json`, `mcp_server/resources/heatmap/package.json` and `.github/review/ux/package.json`
- **Python (pip)**, the embedding server: `docker/embedding/requirements.txt`, which Dependabot regenerates from `requirements.in` with pip-compile
- **Docker**: the base images in `Dockerfile`, `ui/frontend/Dockerfile*` and each service image in `docker/<name>/`. Major versions are left out. Qdrant moves only between patch releases, because it can't skip a minor version when it opens its data, and the embedding server's Python stays on 3.12
- **GitHub Actions**: the pinned actions

Version updates don't react to new advisories. Two repository settings do, as soon as an advisory is published, without waiting for the daily run or a merge: **Dependabot alerts**, which flag a vulnerable pinned dependency and email the maintainers, and **Dependabot security updates**, which open the PR that fixes it. Both are under Settings → Code security and are free for public repositories. Alerts are on for this repository since 3 December 2026, and security updates since 5 December 2026.

Dependabot's pull requests run only the quick checks, like any other pull request, so they need no Dependabot secrets. The integration tests and Demo E2E, which need the API keys, run for the next release.

### Dependency Update Policy

- Security updates are prioritized and should be merged promptly
- Major version updates require manual review for breaking changes
- For the Python packages, Dependabot doesn't offer major versions, because they can change parsing or embeddings. When an advisory's fix needs a major version, pip-audit fails CI and the upgrade is done by hand, with the parsed output compared before and after
- For the web app, Dependabot offers major versions too. They held back for Create React App, which is gone, and a held-back major is how an unfixable advisory builds up. Each one still has to pass the unit tests, lint and the build in CI

## Code Security Measures

### Input Validation

#### Path Traversal Protection

The `/file/{file_path}` endpoint implements comprehensive path traversal protection:

- Double URL decoding to catch encoded attacks (`%2e%2e`, `%252e%252e`)
- Null byte rejection
- Path canonicalization using `Path.resolve()`
- Directory containment verification using `relative_to()`
- Explicit file extension whitelist

#### SQL Injection Prevention

All SQL queries use parameterized queries (`%s` placeholders) for user-supplied values. Dynamic SQL fragments that cannot be parameterized (e.g., `ORDER BY` column names, JSONB path expressions) use **whitelist dictionaries** that map user input to hardcoded SQL strings — user input is never interpolated into SQL.

Specific controls:

- **Sort columns**: `sort_by` API parameter is resolved via a `dict.get()` lookup against a hardcoded map; unrecognised values fall back to a safe default
- **Sort direction**: `sort_order` is normalised to a binary `"ASC"` / `"DESC"` choice
- **Taxonomy filters**: JSONB path expressions use `jsonb_path_exists` with the `vars` argument so taxonomy codes are bound as query parameters; the taxonomy key is validated against `_ALLOWED_TAXONOMY_KEYS`
- **Table names**: derived from `config.json` (operator-controlled), never from user input

#### Data Source Validation

API endpoints validate `data_source` parameters against a whitelist loaded from `config.json`, preventing:

- Cache pollution attacks
- Unintended database connections
- Resource exhaustion

### Untrusted Input Shown to Administrators

On a site that doesn't require sign-in, anonymous visitors can write ratings (page feedback) and activity rows, and administrators read them in the admin screens and in Excel exports. Three controls keep that input from running in an administrator's browser or spreadsheet:

- **Server-side refusal** (`ui/backend/auth/schemas.py`, ratings and activity payloads): a `data:` URL is accepted only as a PNG, JPEG, WebP or GIF image (an SVG can carry script), and a `javascript:` or `vbscript:` value is refused in any link field (`url`, `link`, `href`, `*_url`). Whitespace and control characters inside the scheme are ignored, as browsers ignore them. Other text is stored as typed, because it is shown as text.
- **Links rendered safely** (`ui/frontend/src/utils/safeHref.ts`): a link that comes from stored data (document metadata, ratings, activity, the research PDF export) is made clickable only for `http`, `https`, `mailto` or a path on this site. Word exports link only to full `http(s)` addresses. Feedback screenshots open full size inside the page, never as a document in a new tab.
- **Spreadsheet cells are text** (`ui/backend/utils/excel_text.py`): every export (ratings, activity, LLM usage, citation check) writes cells that start with `=` as text, so a comment such as `=HYPERLINK(...)` is not a formula when the file is opened.

### CORS Configuration

CORS is configured securely:

- **Origins**: Read from `CORS_ALLOWED_ORIGINS` environment variable; defaults to localhost for development (never `*`)
- **Headers**: Read from `CORS_ALLOWED_HEADERS` environment variable; defaults to `Content-Type, Authorization, X-API-Key, X-CSRF-Token, Accept, Accept-Language` (never `*`)
- Explicit HTTP method whitelist (`GET, POST, PUT, PATCH, DELETE, OPTIONS`)
- Credentials supported only for allowed origins

### Request Body Size Limits

Request body size is enforced at the middleware layer (ASVS V13.1.3):

- Requests with `Content-Length` exceeding the limit are rejected with HTTP 413
- Default limit: 2 MB; configurable via `MAX_REQUEST_BODY_BYTES` env var
- GET and other bodyless requests are unaffected

### Error Detail Sanitisation

Production error responses never expose internal details (ASVS V7.1.1, V7.4.1):

- `ValueError` responses return a generic message unless the error matches a known-safe prefix (e.g. `"Invalid data_source:"`)
- Unhandled exceptions return `"Internal server error"` with no stack traces, paths, or internal state
- Full details available when `API_DEBUG=true` (development only)
- Full tracebacks are always logged server-side regardless of debug mode

### Structured Logging

JSON-structured log output for SIEM integration (ASVS V7.1.3):

- `JSONLogFormatter` outputs `{timestamp, level, logger, message, module, function, line}` with UTC ISO 8601 timestamps
- Security-relevant extra fields (`user_id`, `user_email`, `ip_address`, `event_type`, `request_id`) included when present
- Exception tracebacks included in the `exception` field
- Enabled via `LOG_FORMAT=json` env var; plain text remains the default

### Rate Limiting

API endpoints are protected by rate limiting (slowapi):

- Search operations: Configurable via `RATE_LIMIT_SEARCH`
- AI operations: Configurable via `RATE_LIMIT_AI`
- Default operations: Configurable via `RATE_LIMIT_DEFAULT`
- Daily AI spending: `AI_DAILY_COST_LIMIT_USD` caps what the AI features may cost in one UTC day. Past it, every AI request (website, admin test runs, MCP and A2A assistant, LLM translation) is refused with 429 until 00:00 UTC, while search keeps working. See `docs/admin/system-monitoring.md`.

### API Key Authentication

- API key authentication via `X-API-Key` header
- Timing-safe comparison using `secrets.compare_digest()`
- OpenAPI/Swagger docs (`/docs`, `/redoc`, `/openapi.json`) are served in every deployment and need no key

## Container Security

### Dockerfile Best Practices

Hadolint enforces:

- Avoiding `latest` tags for base images
- Minimizing layer count
- Using specific package versions where practical
- Multi-stage builds to reduce attack surface

**One rule is off**: `DL3008`, which asks for every Debian package to be pinned to an exact version. Pinned versions would stop an image taking Debian's security fixes, and old versions disappear from Debian's servers, which breaks the build. Instead each base image is pinned by digest, and Trivy fails the build on any fixable high or critical finding in the installed packages.

### Image Scanning

Trivy scans Docker images for:

- Advisories against the operating-system packages
- Advisories against the application's packages (Python, Node, Go)
- Secrets written into the image

It doesn't check configuration, such as a Dockerfile or Terraform setting that weakens security. Hadolint covers the Dockerfiles; nothing covers the Terraform files yet (see [What the scans don't cover](#what-the-scans-dont-cover)).

Scans are configured for CRITICAL and HIGH severity, and a finding fails the build (the API and service images only when the finding has a fixed version; see [Which checks block a merge](#which-checks-block-a-merge)). Results appear in the `container-scan` and `service-images` job logs; they are not yet uploaded to GitHub Security.

Every image a deployment runs is scanned: the API image, the web image and the six service images. Managed services in the cloud deployments (the database, Redis, load balancers) are kept up to date by the cloud provider.

## API Security

### API Key Authentication

- API key required for all endpoints except `/health`, `/auth/*`, `/users/*`, `/groups/*`, `/ratings/*`, `/activity/*`, `/api-keys`, file serving (`/file/*`, `/pdf/*`), `/document/{id}/thumbnail` and the OpenAPI docs
- Exempt paths are matched by whole path segment: `/docs` covers `/docs` and `/docs/...` but not `/docsearch`
- API key validated using timing-safe comparison
- With the user module on, a request without a key is let through only if its `evidencelab_auth` cookie is a valid session token (signature, audience and expiry are checked). A cookie that is merely present is not enough.
- The key built into the web interface (`REACT_APP_API_KEY`) is public: anyone who loads the site can read it. The API accepts it when sign-in is off or optional, so the open demo works; it is ignored as a credential when sign-in is required (`on_active`), in both the API-key check and the middleware; and MCP and A2A never accept it, even when it is also `API_SECRET_KEY`. Give it its own value so the master key stays private. The API logs a warning at startup when the two are the same.
- Auth routes exempt from API key — protected by their own rate-limiting and CSRF
- With `on_passive` or `off`, the browser build carries the API key (`REACT_APP_API_KEY`), so anyone who loads the site can read it. Treat routes that rely on the key alone as public, and protect anything that changes data with a user check (see [Authorization](#authorization)).

### User Authentication Module

When `USER_MODULE` is set to `on_passive` or `on_active`, fastapi-users provides full user lifecycle management. In `on_passive` mode, authentication is optional and anonymous users can browse freely. In `on_active` mode, all access requires login:

| Control | Implementation |
|---------|---------------|
| **Token storage** | httpOnly cookies only; no localStorage (XSS mitigation) |
| **Token lifetime** | 1-hour JWTs for access; separate configurable lifetimes for reset (24h) and verify (7d) tokens |
| **Session limit** | Each session token carries its sign-in time (`auth_time`), kept by every refresh; a session older than `AUTH_SESSION_MAX_AGE` (default 12 hours, `0` for none) is refused everywhere a session is read |
| **Switched-off accounts** | A session whose account was switched off or removed is refused (401) on every API route, and in MCP and A2A, from the next request |
| **Account details** | `PATCH /users/me` changes only the name; the email address and password are refused (passwords change through the emailed reset link) |
| **First administrator** | `FIRST_SUPERUSER_EMAIL` promotes only an account that verified its address |
| **Linking a Google or Microsoft sign-in** | Linking to an existing account whose address was never verified replaces its password with a random one; every Google or Microsoft sign-in is recorded in the audit log (`oauth_sign_in`) |
| **Cookie flags** | `httponly`, `secure`, `samesite=lax` |
| **CSRF protection** | Double-submit cookie (`evidencelab_csrf` + `X-CSRF-Token` header); cookie cleared on logout/account deletion. A state-changing request that carries the session cookie is refused without both, so removing the CSRF cookie does not skip the check |
| **Secret validation** | `AUTH_SECRET_KEY` must be 32+ chars; insecure defaults rejected |
| **Input validation** | `display_name` max 255 chars, whitespace-stripped, blank-to-None |
| **Password policy** | Minimum length only (configurable via `AUTH_MIN_PASSWORD_LENGTH`); no character-class or breached-password check |
| **Password history** | Prevents reuse of last N passwords; configurable via `AUTH_PASSWORD_HISTORY_COUNT` (default 5, ASVS V2.1.10) |
| **Account lockout** | Lock after N consecutive failures for M minutes; counters reset on password reset (`AUTH_LOCKOUT_THRESHOLD`, `AUTH_LOCKOUT_DURATION_MINUTES`) |
| **Timing-attack mitigation** | Password hash always computed even for non-existent users |
| **Registration control** | Allowed email domains via `AUTH_ALLOWED_EMAIL_DOMAINS`, checked on password registration and on every Google or Microsoft sign-in before an account is made or signed in |
| **Rate limiting** | Per-IP sliding window on `/auth/*` (default 10 req/60s) |
| **Permission model** | Deny-by-default; unauthenticated users see no datasources |
| **Error handling** | Permission failures logged and return empty data (no leak) |
| **Audit logging** | All auth events (login, failure, lockout, register, password reset) logged to `audit_log` table, plus administrators' changes to accounts, groups, group data-source access and documents, document reprocessing, making and deleting API keys, and downloads of the activity log, ratings, LLM usage and Brief check workbooks, each with the address the request came from (`ui/backend/services/admin_audit.py`) |
| **OAuth** | Google and Microsoft SSO with explicit minimal scopes (`openid, email, profile`); callers cannot ask for others. Each sign-in is bound to the browser that started it: `/authorize` sets an httpOnly, SameSite=Lax cookie, scoped to the callback path, holding a PKCE code verifier, and the signed state (10-minute lifetime) carries its S256 challenge. `/callback` refuses unless the state is valid and matches the cookie (constant-time comparison), then sends the verifier with the code so the provider checks it too |
| **Email verification** | Required after registration; token sent via SMTP |

### Active Authentication Enforcement (`on_active` mode)

When `USER_MODULE_MODE=on_active`, the `ActiveAuthMiddleware` enforces authentication on **all data endpoints** at the middleware layer. This ensures that no data endpoint can be accessed without valid credentials, even if an individual route handler lacks its own auth dependency.

#### How It Works

The middleware intercepts every incoming request and validates credentials before the request reaches any route handler. It checks (in order):

1. **API key** — `X-API-Key` header compared against `API_SECRET_KEY` using `secrets.compare_digest()` (timing-safe)
2. **Bearer token** — `Authorization: Bearer <jwt>` header decoded with HS256 and audience `["fastapi-users:auth"]`
3. **Session cookie** — `evidencelab_auth` httpOnly cookie decoded with the same JWT secret and audience

If none of the above yield a valid credential, the middleware returns `401 {"detail": "Authentication required"}` without forwarding the request.

#### Exempt Paths

The following paths are exempt from middleware authentication because they either have their own auth mechanisms or must be publicly accessible. A prefix covers the path itself and paths beneath it, matched by whole segment, so `/docs` does not exempt `/docsearch`:

| Path prefix | Reason |
|-------------|--------|
| `/health` | Health check endpoint (monitoring/load balancer probes) |
| `/auth/` | Login, register, verify, password reset — has own auth flow |
| `/config/auth-status` | Frontend feature flag (must be accessible before login) |
| `/users/` | Protected by fastapi-users `current_active_user` dependency |
| `/groups/` | Protected by fastapi-users `current_superuser` dependency |
| `/ratings/` | Signed-in users; anonymous visitors only when `features.anonymous_ratings` is on; the admin routes need `current_superuser` |
| `/api-keys` | Protected by fastapi-users `current_superuser` dependency |
| `/docs`, `/redoc`, `/openapi.json` | OpenAPI docs (served in every deployment) |
| `OPTIONS` | CORS preflight requests |

`/activity/` is not exempt. Its log and summary routes also take anonymous visitors, for sites without required sign-in, so on a site that requires sign-in this middleware is what refuses people who aren't signed in.

#### Security Properties

| Property | Detail |
|----------|--------|
| **Scope** | Only active when `USER_MODULE_MODE == "on_active"` |
| **Layer** | Starlette middleware — runs before all route handlers |
| **JWT validation** | Verifies signature, expiry, and audience claim |
| **API key comparison** | Timing-safe via `secrets.compare_digest()` |
| **Fail-closed** | Denies by default; only permits explicitly validated credentials |
| **Logging** | Denied requests logged with method, path, and client IP |
| **Test coverage** | 23 dedicated unit tests covering all auth paths and edge cases |

#### Relationship to Other Auth Controls

The middleware provides **defense in depth** alongside existing controls:

- **`/config/datasources`** — already denies unauthenticated users (returns empty list); the middleware adds a hard 401 for all other data endpoints
- **fastapi-users routes** (`/users/`, `/groups/`, etc.) — have their own `Depends(current_active_user)` checks; the middleware exempts these to avoid double-validation
- **API key auth** — the middleware accepts the same `API_SECRET_KEY` used elsewhere, so programmatic API access continues to work
- **Frontend login wall** — `AuthGate` component blocks UI access; the middleware ensures the same protection at the API layer

### Authorization

- Data source access controlled via whitelist validation and group-based RBAC
- File serving restricted to specific directories and file types
- Superusers bypass datasource filtering; regular users see only granted sources
- Changing documents and running the pipeline require a signed-in superuser: editing a document's contents (`PUT /document/{id}/toc`), its metadata (`PATCH /documents/{id}`), reprocessing (`POST /documents/{id}/reprocess`, `POST /documents/{id}/reprocess-toc`), the queue status (`GET /queue/status`) and processing logs (`GET /document/{id}/logs`). The API key alone is not enough, and without the user module these routes always refuse. The UI shows these controls only to superusers.

### Security Headers

Application-level security headers middleware provides defence-in-depth:

- `Content-Security-Policy` — configurable via `CSP_POLICY` env var; defaults to strict self-only policy with `frame-ancestors 'none'`, SHA-256 hash-based inline script allowlisting (no `'unsafe-inline'` in `script-src`), and explicit `connect-src` for analytics domains
- `X-Content-Type-Options: nosniff` — prevents MIME-sniffing
- `X-Frame-Options: DENY` — prevents clickjacking
- `Referrer-Policy: strict-origin-when-cross-origin` — limits referrer leakage
- `Permissions-Policy` — restricts camera, microphone, geolocation
- `Strict-Transport-Security` — HSTS with `preload` directive when HTTPS is configured; warning logged when `AUTH_COOKIE_SECURE=false`
- `Cache-Control: no-store` + `Pragma: no-cache` on sensitive endpoints (`/auth/`, `/users/`, `/groups/`, `/ratings/`, `/activity/`) — prevents browsers and proxies from caching tokens or personal data (ASVS V8.1.4)

These headers are added by the API to its own responses. The web pages and static files are served by nginx (`ui/frontend/nginx.conf`), which sets its own headers from one file, `ui/frontend/nginx-security-headers.conf`: `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`, and a `Content-Security-Policy`. nginx drops server-level headers for any `location` that sets an `add_header` of its own, so every such location includes the file again; `tests/unit/test_nginx_security_headers.py` fails if one does not.

The pages' `Content-Security-Policy` is filled in when the ui container starts (`ui/frontend/render-nginx-conf.sh`), from `UI_CSP_POLICY` or this default:

```
default-src 'self'; script-src 'self' https://*.googletagmanager.com; style-src 'self' 'unsafe-inline';
img-src 'self' data: https:; font-src 'self'; connect-src 'self' https://*.google-analytics.com
https://*.analytics.google.com https://*.googletagmanager.com; worker-src 'self';
frame-ancestors 'none'; object-src 'none'; base-uri 'self'
```

- Scripts and workers come from the site only. Google Analytics is the exception, and the app loads it only when it is configured and the visitor accepts analytics cookies.
- There is no inline script and no `eval`. Vite writes the app as files only, and `scripts/check-build.js` fails the production build if `index.html` has an inline script or a script uses `eval` or the `Function` constructor. It also fails on source maps and on a font written into a stylesheet as a `data:` address, which `font-src 'self'` blocks. The charts load only the chart types the app draws (`src/components/charts/Plot.tsx`): plotly.js's full bundle includes map charts whose code calls `eval`.
- The PDF viewer loads PDF.js from the site. `scripts/copy-pdfjs.js` copies it from the `pdfjs-dist` version in `package-lock.json` into the build at `/pdfjs/<version>/`.
- PDF.js runs without WebAssembly (`useWasm: false`, using its JavaScript image decoders), so the policy needs no `'wasm-unsafe-eval'`.
- The app's typefaces (Poppins and Open Sans) are bundled from `@fontsource` and served from the site, not loaded from Google Fonts, so `style-src` and `font-src` need no outside address and visitors' browsers do not contact Google for them.
- Styles allow inline, because React and the MCP consent page set style attributes.
- `form-action` is left out: it does not fall back to `default-src`, and the MCP consent form's answer redirects to the MCP client's own address.
- A deployment that loads other outside assets sets `UI_CSP_POLICY`. The container refuses a value with a line break or any of `| & \ " $`.

Production deployments via Caddy additionally include:

- Automatic HTTPS with Let's Encrypt
- API key validation for protected endpoints
- Proper proxy headers (X-Real-IP, X-Forwarded-For, X-Forwarded-Proto)

## Development Security Practices

### Environment Variables

- Sensitive values stored in `.env` files (gitignored)
- `.env.example` provides templates without real values
- Secrets managed via GitHub Actions secrets for CI/CD
- `AUTH_SECRET_KEY` is **required** in production — Docker Compose uses `:?` syntax to fail-fast if unset; startup logs a CRITICAL warning for insecure or short values (ASVS V14.1.2)

### Secret Management

- `detect-secrets` baseline prevents new secrets from being committed
- Gitleaks provides additional coverage with comprehensive patterns (configured in `gitleaks.toml`)
- Pre-commit hooks catch secrets before they enter git history

### Secure Coding Guidelines

1. **Never hardcode secrets** - Use environment variables
2. **Validate all input** - Especially file paths and user-provided data
3. **Use parameterized queries** - Prevent SQL injection
4. **Avoid dangerous functions** - `eval()`, `exec()`, `subprocess` with `shell=True`
5. **Keep dependencies updated** - Review Dependabot PRs promptly
6. **Follow least privilege** - Containers and services should have minimal permissions

## OWASP ASVS L2 Compliance

The project targets OWASP ASVS Level 2 compliance. Current estimated coverage is **~82%** across the 14 ASVS verification categories. Key controls mapped to ASVS requirements:

| ASVS Requirement | Control | Status |
|------------------|---------|--------|
| V2.1.10 | Password history / reuse prevention | Done |
| V7.1.1, V7.4.1 | Error detail sanitisation | Done |
| V7.1.3 | Structured JSON logging | Done |
| V8.1.4 | Sensitive endpoint cache control | Done |
| V13.1.3 | Request body size limits | Done |
| V14.1.2 | Startup credential validation | Done |
| V14.4.3 | CSP with hash-based inline scripts | Done |

## Security Checklist for Contributors

Before submitting a PR, ensure:

- [ ] No hardcoded secrets or credentials
- [ ] Input validation for user-provided data
- [ ] All SQL uses parameterized queries — no f-string/format interpolation of user input
- [ ] Dynamic SQL fragments (ORDER BY, JSONB paths) use whitelist lookups, not interpolation
- [ ] Pre-commit hooks pass (including Bandit, Gitleaks)
- [ ] No new security warnings in CI
- [ ] Sensitive operations are properly authenticated
- [ ] File operations validate paths against allowed directories

## Cryptographic Algorithms

### Algorithms in Use

| Mechanism | Algorithm | Notes |
|-----------|-----------|-------|
| Transport (HTTPS) | TLS 1.2/1.3, AEAD ciphers only (AES-GCM, ChaCha20-Poly1305) | Enforced in Caddyfile; TLS 1.0/1.1 disabled |
| Password hashing | bcrypt (work factor 12, via fastapi-users) | Adaptive, salted |
| JWT signing | HS256 (HMAC-SHA256) | 256-bit secret, minimum 32 chars enforced at startup |
| API key storage | SHA-256 (a 7-character prefix of the hash is shown to admins; the full hash is used for lookup) | One-way. The key itself is shown once, when made, and never stored |
| CSRF token comparison | `secrets.compare_digest` (constant-time) | stdlib |
| OAuth 2.0 | Authorization code flow with PKCE (S256) via httpx-oauth; state is a signed JWT bound to a browser cookie | No custom crypto |

### Algorithms Explicitly Not Used

MD4, MD5 (for security purposes), RC4, single DES, 3DES, SHA-1 (for security purposes), unauthenticated CBC, ECB, Dual_EC_DRBG. MD5 and SHA-1 appear in maintenance scripts only as non-cryptographic file-change detectors, explicitly flagged `usedforsecurity=False`.

## Tools Reference

| Tool | Purpose | Documentation |
|------|---------|---------------|
| Bandit | Python SAST | https://bandit.readthedocs.io/ |
| Hadolint | Dockerfile linting | https://github.com/hadolint/hadolint |
| detect-secrets | Secret detection | https://github.com/Yelp/detect-secrets |
| Gitleaks | Secret detection | https://github.com/gitleaks/gitleaks |
| pip-audit | Python dependency scanning | https://github.com/pypa/pip-audit |
| npm audit | JS dependency scanning | https://docs.npmjs.com/cli/v8/commands/npm-audit |
| Trivy | Container scanning | https://aquasecurity.github.io/trivy/ |
| cyclonedx-bom | Python SBOM generation | https://github.com/CycloneDX/cyclonedx-python |
| @cyclonedx/cyclonedx-npm | JavaScript SBOM generation | https://github.com/CycloneDX/cyclonedx-node-npm |
| eslint-plugin-security | JS security linting | https://github.com/eslint-community/eslint-plugin-security |

## Changelog

- **2026-12-16**: A failed check on `main` stops its image from being published
  - New section: [What a failed check stops](#what-a-failed-check-stops)
  - CodeQL checks all the code on a pull request, not only the changed lines
  - The high CodeQL findings are fixed in the code, except three lines the owner accepted (see the `codeql` job). No query was switched off and no finding was dismissed in GitHub

- **2026-12-06**: This document says what happens when an advisory is published and what the scans don't cover
  - New sections: [When a new advisory is published](#when-a-new-advisory-is-published) and [What the scans don't cover](#what-the-scans-dont-cover)
  - Dependabot's list includes the service images and the embedding server's packages
  - Image scanning no longer claims a configuration check: CI's Trivy scans look for advisories and secrets only

- **2026-12-05**: Every service image is built, pinned and scanned
  - Caddy, Postgres, Qdrant and the embedding server had run from upstream images that nobody scanned, pulled by names that move. Production's had dozens of critical and high advisories with fixes. Each service now runs Evidence Lab's own build from `docker/<name>/`, which starts from the official image pinned by digest and installs its operating-system updates. Caddy and `gosu` are rebuilt with a current Go
  - The embedding server is Evidence Lab's own small server in place of infinity, which can't run on the transformers releases that fix its advisories. It keeps infinity's interface and settings
  - CI's new `service-images` job lints, builds and scans all six images. It blocks a pull request that changes an image, and runs on every release and every daily scan
  - Qdrant runs in Docker on the single-server production setup, so it is scanned and updated like the rest, and its web dashboard is removed
  - Postgres and the embedding server listen only on the server's own address (`127.0.0.1`) in the production compose file
  - The web image's nginx base is pinned by digest
  - The Qdrant instance in the AWS deployment installs Amazon Linux's security updates when it starts and every night at 03:00 UTC. Amazon Linux 2023 installs none by itself
  - `tests/unit/test_service_images.py` fails if an unpinned or unpublished image comes back

- **2026-12-05**: The web app builds with Vite, and its npm audit fails CI
  - Create React App (`react-scripts`), which is no longer maintained and had advisories with no fixed version, is replaced by Vite for the build and development server and Vitest for the unit tests. Every web app package is on a current version, and `npm audit` finds nothing at any severity, dev dependencies included, with no overrides or exceptions
  - The web app's npm audit now fails a pull request and the weekly scan on a high or critical advisory, dev dependencies included. A unit test fails if it goes back to only reporting
  - `scripts/check-build.js` fails the production build on an inline script, a source map, a font written in as a `data:` address, or `eval`. The charts use only the plotly.js chart types the app draws, which drops the map charts' `eval` and halves the page's script
  - The web image builds on Node 22, pinned by digest like the Python image
  - ESLint runs as `npm run lint` in CI with the rules Create React App's build enforced (eslint-plugin-security, SonarJS with cognitive complexity of at most 20, the rules of React hooks)
- **2026-12-05**: API key audit entries record the address
  - Making or deleting an API key writes its `api_key_created` or `api_key_deleted` entry with the address the request came from, like the other administrator actions. Before, these entries named the administrator but not the address
- **2026-12-03**: Close gaps in what the API gives away
  - Admin-made API keys are shown once, when made. Only their SHA-256 hash is stored; migration `0051_drop_stored_api_key_values` deletes the encrypted copies that let an administrator read keys back, and the keys keep working. `KEY_ENCRYPTION_KEY` is no longer used. The `/api-keys/legacy` route, which returned the server's own `API_SECRET_KEY` to any administrator, is removed
  - A state-changing request that carries the session cookie must carry the CSRF cookie and matching header. Before, a request without the CSRF cookie was not checked at all
  - An AI summary or Research Assistant answer that fails part-way sends the user a fixed message and logs the cause, instead of the raw error text, which could name servers, model deployments or SQL. Messages written for the user (the day's AI limit, a summary the user can fix, the busy message) are kept. The A2A server's internal error no longer includes the exception text
  - `/docsearch` refuses a `limit` above `DOCSEARCH_MAX_RESULTS` (default 50,000) or below 1. Before, any number was accepted
  - The production web build has no source maps (`GENERATE_SOURCEMAP=false`), so the site does not publish the app's readable source
  - Documented `DEFAULT_DATA_SOURCE` in `.env.example` and the pipeline configuration guide
- **2026-12-03**: The dependency, Dockerfile and API image scanners fail CI
  - pip-audit, Hadolint (now on all three Dockerfiles) and Trivy on the API image fail a pull request and the weekly scan when they find something. Before, they only wrote to the job log. A unit test fails if one goes back to only reporting
  - Cleared their findings: docling, transformers, sentence-transformers, pillow, lxml, black, pytest and the other flagged Python packages are upgraded. `deep-translator`, which has an advisory with no fixed version, is replaced by a direct call to Google Translate's web page
  - The API image installs no recommended Debian packages it doesn't use, and its base images are pinned by digest. The unused `Dockerfile.base` and `ui/backend/Dockerfile` are removed
  - Dependabot alerts are on, and Dependabot checks for updates weekly instead of monthly
- **2026-12-03**: The audit log records administrators' changes and downloads
  - Switching accounts on or off, making administrators, deleting accounts, group changes, group membership, group data-source access, document edits, reprocessing, and the four Excel downloads each write an `audit_log` entry naming the administrator and what changed
- **2026-12-03**: Account details, session limit and switched-off accounts
  - `PATCH /users/me` (and the admin's `PATCH /users/{id}`) no longer change an account's email address or password
  - `FIRST_SUPERUSER_EMAIL` promotes only an account that has verified its address, and no longer marks it verified
  - A Google or Microsoft sign-in linked to an account whose address was never verified replaces that account's password with a random one; every such sign-in, not only the first, is recorded in the audit log
  - Sessions end `AUTH_SESSION_MAX_AGE` after sign-in (default 12 hours); sessions issued before this change are refused once, so everyone signs in again
  - A session whose account was switched off or removed is refused on every API route and in MCP and A2A, not only on routes that name a data source
- **2026-12-03**: Allowed email domains apply to Google and Microsoft sign-in
  - `AUTH_ALLOWED_EMAIL_DOMAINS` is now checked in the Google and Microsoft sign-in callback, before an account is made or linked and before a session starts. Before, only password registration checked it, so an account at any domain the provider vouched for could sign in and join the default group
  - A refused sign-in returns to the page with `sign_in=not_allowed`; the sign-in screen says why, and its provider button asks for the account picker. The log records the domain, not the address
- **2026-11-23**: Sign-in-required sites keep the activity log for signed-in people, and MCP client registration is limited
  - The `on_active` middleware no longer exempts `/activity/`: on a site that requires sign-in, logging a search or its summary needs a valid session or key, as data routes do. Sites without required sign-in still log anonymous visitors
  - `POST /mcp/register` reads at most 16 KB, accepts at most 10 `redirect_uris` of at most 2,048 characters and a `client_name` of at most 200, and refuses a body that is not a JSON object, with the RFC 7591 error codes. At most 1,000 registrations are kept; a new one replaces the oldest that never got a token
- **2026-11-23**: Serve PDF.js from the site and restrict the pages' scripts
  - The PDF viewer loads PDF.js 6.5.438 from the site instead of cdnjs (3.11.174); the version comes from `package-lock.json`
  - The web pages' `Content-Security-Policy` now restricts scripts, styles, images, fonts, connections and workers, configurable per deployment with `UI_CSP_POLICY`
  - The production build has no inline script (`INLINE_RUNTIME_CHUNK=false`)
  - The typefaces are served from the site instead of Google Fonts
- **2026-11-17**: Tighten API access checks and page headers
  - Document write and pipeline routes (contents and metadata edits, reprocessing, queue status, processing logs) now require a signed-in superuser instead of the API key alone; the UI shows those controls only to superusers
  - The API-key check now verifies the session cookie's token instead of accepting any cookie value
  - Exempt paths in the API-key check and the `on_active` middleware are matched by whole path segment through one shared helper (`ui/backend/auth/request_checks.py`)
  - `reprocess-toc` checks the data source against `config.json` before queueing
  - nginx now sends the security headers, plus HSTS and a framing/plugin CSP, on the web pages and static files; they were missing because locations with their own `add_header` dropped the server-level ones
  - Corrected this file where it did not match the code: CI dependency and image scans report but do not block, Trivy results are not uploaded as SARIF, the OpenAPI docs are served in every deployment, and the password policy checks length only
- **2026-11-17**: Keep anonymous input from running in admin screens and exports
  - Ratings and activity payloads refuse non-raster `data:` URLs and `javascript:`/`vbscript:` link values
  - Admin screens and the research PDF export render links from stored data only for `http`, `https`, `mailto` and site paths; Word exports link only to `http(s)` addresses
  - Feedback screenshots open full size in the page instead of a new tab
  - Spreadsheet exports write formula-looking cells as text
- **2026-11-17**: The web interface's public key no longer opens MCP, A2A or sign-in-required mode
  - MCP and A2A refuse `REACT_APP_API_KEY`, even when it is also `API_SECRET_KEY` or an admin-created key; signed-in users and other keys still work
  - With `on_active`, the API-key check and the middleware ignore that key as a credential
  - The API accepts a `REACT_APP_API_KEY` that differs from `API_SECRET_KEY`, so the two can be separated; the demo, CI and dev compose now use separate values, and the API warns at startup when they are the same
- **2026-11-17**: MCP sign-in asks for consent and is tied to the browser that started it
  - `/mcp/authorize` sets a short-lived, httpOnly cookie in the starting browser; `/mcp/complete` refuses any other browser, so a link to someone else's request cannot connect their app to your account
  - `/mcp/complete` shows which client is asking and where it will be sent; the answer is a same-origin POST with a one-time token, and denying returns `error=access_denied`
  - MCP access tokens carry their own audience (`evidencelab:mcp`): MCP and A2A accept them, the web app does not; only a web sign-in session can answer the consent page
- **2026-11-17**: Limit what one request can cost
  - AI routes (AI summary, assistant, highlight, Brief outline and revise) accept only a model listed in `config.json`, and at most the output tokens `config.json` sets for it (`ui/backend/utils/llm_request_limits.py`)
  - Search `limit` is capped by `SEARCH_MAX_LIMIT` (default 10000) and highlight text by `HIGHLIGHT_MAX_TEXT_CHARS` (default 50000)
  - The MCP and A2A rate limits (`RATE_LIMIT_MCP_SEARCH`, `RATE_LIMIT_MCP_AI`), documented but never applied, are now enforced per caller (signed-in user or API key) rather than per client address

- **2026-04-12**: Fix SQL injection via `sort_by` and taxonomy filter parameters (#264)
  - Replaced f-string interpolation of `sort_by` in `ORDER BY` clause with a whitelist dictionary lookup (hardcoded SQL fragments only)
  - Replaced f-string interpolation of taxonomy codes in `jsonb_path_exists` with parameterized `vars` argument (`jsonb_build_object('v', %s::text)`)
  - Added `_ALLOWED_TAXONOMY_KEYS` frozenset to validate taxonomy keys before use in JSONB path expressions
  - Added "SQL Injection Prevention" section to SECURITY.md documenting all controls
  - Added 15 regression tests covering injection attempts, whitelist fallback, and parameterisation
- **2026-03-31**: Document cryptographic algorithms (OpenSSF Best Practices)
  - Added "Cryptographic Algorithms" section listing all algorithms in use
  - Documented Fernet (AES-128-CBC + HMAC-SHA256) Encrypt-then-MAC construction and why it is not vulnerable to known CBC-mode attacks
  - Documented algorithms explicitly not used (MD5, RC4, SHA-1, unauthenticated CBC, ECB, etc.)
- **2026-03-30**: Bandit upgrade and severity threshold increase
  - Upgraded Bandit from 1.7.7 to 1.9.4 (latest)
  - Raised threshold from HIGH-only (`-lll`) to MEDIUM+HIGH (`-ll`)
  - Fixed B310 (urlopen scheme audit): added explicit `https://` / `http://` scheme validation in `azure_foundry_reranker.py` and `search_models.py` before calling `urlopen()`
  - Documented four globally-skipped checks with justifications in `.pre-commit-config.yaml`: B310 (scheme validated in code), B608 (table names from config, not user input), B104 (intentional 0.0.0.0 bind), B615 (model ID from operator config)
- **2026-03-10**: ASVS L2 Tier 1 + Tier 2 hardening (33 new tests)
  - Added request body size limit middleware — rejects >2 MB with HTTP 413 (`MAX_REQUEST_BODY_BYTES`, ASVS V13.1.3)
  - Added error detail sanitisation — production responses never expose internals (`API_DEBUG`, ASVS V7.1.1 / V7.4.1)
  - Added startup credential validation — CRITICAL log on insecure `AUTH_SECRET_KEY`; Docker Compose fails-fast if unset (ASVS V14.1.2)
  - Hardened CSP with SHA-256 hash for inline GA script — removed need for `'unsafe-inline'` in `script-src` (ASVS V14.4.3)
  - Added structured JSON logging via `LOG_FORMAT=json` for SIEM ingestion (ASVS V7.1.3)
  - Added password history — prevents reuse of last N passwords (`AUTH_PASSWORD_HISTORY_COUNT`, ASVS V2.1.10)
  - Added Alembic migration `0016_add_password_history` (nullable JSONB column)
  - Added `Cache-Control: no-store` on sensitive endpoint responses (ASVS V8.1.4)
- **2026-03-03**: Active authentication enforcement middleware
  - Added `ActiveAuthMiddleware` for `on_active` mode — denies unauthenticated requests to all data endpoints
  - Middleware validates JWT cookies, Bearer tokens, and API keys at the Starlette layer (before route handlers)
  - Fail-closed design: denies by default, only permits explicitly validated credentials
  - Exempt paths for health checks, auth flows, and routes with their own fastapi-users dependencies
  - Frontend `AuthGate` component enforces login wall in the UI for `on_active` mode
  - 23 dedicated unit tests covering all auth paths, exempt routes, and edge cases
- **2026-03-01**: Security hardening for enterprise pen testing
  - Added Content-Security-Policy header (env-configurable via `CSP_POLICY`)
  - Changed CORS `allow_headers` from `*` to env-configurable whitelist (`CORS_ALLOWED_HEADERS`)
  - Added `display_name` input validation (max 255 chars, whitespace stripping)
  - Moved email domain whitelist check to registration only (no longer triggers on password change)
  - Added lockout counter reset on successful password reset
  - Separated token lifetimes: reset tokens (24h) and verification tokens (7d) independently configurable
  - Added warning log when no default group is configured for new users
  - Added CSRF cookie clearing on account deletion
  - Added explicit minimal OAuth scopes (`openid, email, profile`) for Google and Microsoft
  - Added HSTS `preload` directive for HSTS preload list eligibility
  - Added warning log when `AUTH_COOKIE_SECURE` is disabled (HTTP-only development)
- **2026-03-01**: User authentication & permissions module
  - Added cookie-based JWT auth with httpOnly, secure, samesite=lax flags
  - Added CSRF double-submit cookie middleware (`evidencelab_csrf`)
  - Added security response headers middleware (X-Content-Type-Options, X-Frame-Options, etc.)
  - Added per-IP rate limiting on auth endpoints (sliding window)
  - Added account lockout with timing-attack mitigation
  - Added password complexity validation (length + digit + letter)
  - Added email domain whitelisting for registration
  - Added immutable audit log table for all auth events
  - Added group-based RBAC with deny-by-default datasource permissions
  - Added Google and Microsoft OAuth2 SSO support
  - Exempted `/auth/*` routes from API key requirement
- **2026-02-05**: Comprehensive security policy
  - Added Bandit for Python SAST
  - Added Hadolint for Dockerfile linting
  - Added Gitleaks for enhanced secret detection
  - Added eslint-plugin-security for frontend
  - Added pip-audit and npm audit to CI
  - Added Trivy container scanning
  - Configured Dependabot for automated updates
  - Fixed CORS misconfiguration
  - Fixed path traversal vulnerability
  - Added data source validation
