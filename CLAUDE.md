# Evidence Lab

AI-powered document analysis and search platform. Ingests PDFs/Word docs through a processing pipeline (parse, chunk, summarize, tag, index) and exposes hybrid semantic search, a research assistant, and AI protocol integrations (MCP, A2A).

## Architecture

Monorepo with five subsystems sharing `config.json` and databases:

```
pipeline/          # Document processing (Celery workers, Docling parsing, LLM tagging)
ui/backend/        # FastAPI REST API (port 8000) — search, assistant, auth, admin
ui/frontend/       # React 18 + TypeScript SPA (port 3000)
mcp_server/        # Model Context Protocol server (port 8001) — Claude/ChatGPT integration
a2a_server/        # Agent-to-Agent protocol server (port 8001) — Google ADK, CrewAI
```

**Stack:** Python 3.12, FastAPI, Celery + Redis, SQLAlchemy 2.0, Alembic, Qdrant (vector DB), PostgreSQL 16 (pgvector), React 18, TypeScript, LangChain/LangGraph.

**Key config files:**
- `config.json` — central source of truth for datasources, models, pipeline settings, field mappings
- `.env` / `.env.example` — API keys, DB connections, feature flags, auth mode
- `docker-compose.yml` — full local dev stack (qdrant, postgres, redis, embedding-server, api, pipeline, mcp, ui)

### Production Deployment

Traffic flow: **Caddy** (HTTPS/Let's Encrypt, ports 80/443) → **nginx** (static React assets + internal proxy) → **FastAPI** (port 8000, localhost-only).

```
Internet → Caddy (:443) → nginx in ui (:80) ─┬─ static assets (1yr cache, gzip)
                                               ├─ /api/*    → api:8000 (strips /api)
                                               ├─ /mcp/*    → mcp:8001 (300s timeout, no buffering)
                                               ├─ /a2a/*    → mcp:8001 (300s timeout, no buffering)
                                               └─ /* (SPA)  → index.html
```

Key files: `docker-compose.prod.yml`, `Caddyfile`, `ui/frontend/Dockerfile.prod`, `ui/frontend/nginx.conf`.

Notes:
- Frontend is a multi-stage build: `node:22-alpine` (pinned by digest) builds React with Vite → `nginx:alpine-slim` (pinned by digest) serves static files. `REACT_APP_*` env vars are **baked in at build time** (Vite's `envPrefix`, read through `src/config.ts` with `import.meta.env`) — Docker rebuild required to change.
- Qdrant, Postgres, the embedding server and Caddy run in Docker from Evidence Lab's own builds in `docker/<name>/` (see Service images below). Qdrant and Postgres publish only on `127.0.0.1`; containers reach Qdrant at `http://qdrant:6333`. Until December 2026 Qdrant ran on the host via systemd.
- Pipeline service is commented out in prod compose by default.
- API binds to `127.0.0.1:8000` — never publicly exposed.

### Service images (`docker/`)

Every service runs Evidence Lab's own build, never an upstream image by name. Each `docker/<name>/Dockerfile` starts from the official image pinned by digest, installs its operating-system updates and, where needed, rebuilds Go programs with a current Go:

| Folder | Service | Runs in |
|---|---|---|
| `docker/caddy` | Caddy, HTTPS in front of everything | prod compose |
| `docker/postgres` | Postgres 16 + pgvector, Debian bookworm (glibc collation 2.36, so don't change the Debian release without a reindex plan) | every compose file |
| `docker/qdrant` | Qdrant, web dashboard removed | every compose file; the Qdrant VM in each cloud |
| `docker/embedding` | Evidence Lab's sentence-transformers server with infinity's interface (`infinity_emb v2`, `INFINITY_*` settings) | every compose file; the embedding service in each cloud |
| `docker/redis`, `docker/mailpit` | development only | dev compose |

- CI's `service-images` job lints, builds and Trivy-scans each one (pull requests that change its folder, releases, the daily scan). Dependabot moves the pins; Qdrant only between patch releases, because Qdrant can't skip a minor version when it opens its data.
- Publish images publishes `evidencelab-qdrant` and `evidencelab-embedding` with the Python image's tags, before the Python image. Terraform runs `<evidencelab_image>-qdrant` and `-embedding` at the tag in front of `evidencelab_version`'s digest. A moving tag (`main`) gives a moving Qdrant: the AWS instance pulls at every start.
- The embedding server's `requirements.txt` pins `torch==2.15.0` without `+cpu` so pip-audit can look it up (`--strict`); pip still installs the CPU build, and the Dockerfile fails if it doesn't.
- Changing the Qdrant start script stops and starts the AWS instance (index kept). On Azure and GCP a new script would replace the VM and delete the index, so their VMs ignore script changes: a new Qdrant image applies to new VMs only.

### Published Images (Docker Hub + GHCR)

`.github/workflows/publish-images.yml` publishes the Python image (`Dockerfile` target `runtime`: API, MCP server, pipeline) for `linux/amd64` and `linux/arm64` to Docker Hub `astrobagel/evidencelab` and GHCR `ghcr.io/dividor/evidencelab`. It runs by itself; nobody publishes by hand.

| Trigger | Docker tags |
|---|---|
| Merge to `main` (every PR) | builds once, waits for the commit's own CI run on `main`, and only if it passed adds `sha-<7 chars>` (fixed) and `main` (moves to the newest commit) |
| Push to a `release-X.Y` patch branch | the same: `sha-<7 chars>` and `release-X.Y` |
| Tag `vX.Y.Z-rc.N` | starts the release tests (CI and Demo E2E on the tag), waits up to 150 min for them, then adds `X.Y.Z-rc.N` to that commit's image, no rebuild |
| Tag `vX.Y.Z` (annotated; message = headline) | adds `X.Y.Z`, plus `X.Y`/`latest` when newest; publishes the GitHub release from `CHANGELOG.md` |
| Every PR to `main` or `release-*` | build only, both platforms, no push; `build (amd64)` and `build (arm64)` are required checks |

- **No image gets a name before CI passed on its commit** (`scripts/release/wait_for_runs.sh`, with `release_tags.py check-branch-ci` on a merge and `check-tested` on a tag; `test_ci_scanners_block.py` guards the order). Some deployments follow `main`, so this is what stops a failed test or scan from being deployed. Until 16 December 2026 the image was published whatever CI said.
- Releases are tags on tested commits of `main` (CONTRIBUTING.md "Release Process"): no `rc/` or `release/` branches. `scripts/release/release_tags.py` decides the image names, notes and titles (tests: `tests/unit/test_release_tags.py`). A version tag needs `CHANGELOG.md`'s entry at the tagged commit, an image already published for that commit, and passing release runs of CI and Demo E2E for that commit, or nothing is published. Only runs started by a `vX.Y.Z-rc.N` tag or a `release-X.Y` push count; runs on `main` don't (`release_tags.py check-tested`; `--missing-is-pending` makes a candidate wait instead of refusing, exit code 3). Re-tagging copies the index, so every name has the same digest.
- **Every PR adds its own lines to `## [Unreleased]` at the top of `CHANGELOG.md`** (CONTRIBUTING.md "Changelog format"). Anything people already running Evidence Lab must do or check when they upgrade goes under **Breaking changes** in its `### Upgrade Notes`. A version tag is refused while `## [Unreleased]` still lists changes, because everything merged at the tagged commit is in the release.
- Push credentials: GitHub environment `dockerhub` (only `main`, `release-*` and `v*` tags may use it), secrets `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` (Read & Write PAT), repo variable `DOCKERHUB_NAMESPACE=astrobagel`. The repo-level `DOCKERHUB_*` secrets are only for CI pull rate limits. A failed "Log in to Docker Hub" step means the token expired: the user creates a new one; never ask for it in chat.
- **The web interface is deliberately not published.** Its build bakes in `REACT_APP_API_KEY` or the sign-in mode, `config.json` and branding, so a shared image either gets 401s from the API or exposes a key. `docker-compose.hub.yml` pulls the Python image, mounts `config.json` at `/app/config.json`, and builds the UI locally with the production build args. Don't add a UI image without runtime configuration, and never bake a key into a published image.
- Releases before v1.6.5 were tagged before the workflow existed and have no images.

### What CI runs where

- **Every PR, and every merge to `main`:** the quick checks, about ten minutes, all required: `code-quality`, `security-scan` (pip-audit, npm audit, Bandit, Hadolint, Gitleaks, zizmor), `codeql` (python, javascript-typescript, actions), `tests`, `ui-tests`, `terraform`, `docs-check`, `build (amd64)`/`build (arm64)`, and `container-scan` (PRs only: the web image always, the API image only when `scripts/ci/image_inputs.py` says the PR changes its inputs).
- **A release** (`vX.Y.Z-rc.N` tag or `release-X.Y` push): the quick checks plus `integration-tests` (~30 min), the full `container-scan`, `sbom`, and Demo E2E (~30 min, two providers). These block the release, not PRs. Never move them back onto PRs or Dependabot PRs: the owner decided this on 5 December 2026.
- **Every day at 05:00 UTC and by hand:** `code-quality`, `security-scan`, `codeql`, the full `container-scan` and `service-images` on `main`; a failure opens an issue via `scan-issue`.
- Every scanner fails its job on high and critical findings: CodeQL on a score of 7.0 or more (`scripts/ci/codeql_gate.py`) anywhere in the code, on pull requests too (`CODEQL_ACTION_DIFF_INFORMED_QUERIES: "false"`, because CodeQL's default there reports only on changed lines), zizmor on any finding at all. The only findings CodeQL's gate lets through are the three lines that check an Admin > API Keys key's SHA-256 fingerprint (`ACCEPTED` in the gate; the owner accepted them on 17 December 2026, because a slow hash would stop every issued key working). Never add to that list without the owner's decision. No report-only steps, ever (`tests/unit/test_ci_scanners_block.py` guards this; `tests/unit/test_ci_schedule.py` guards what runs where).
- **Rules for changing a workflow** (zizmor fails the build otherwise; run `uvx zizmor@1.33.1 --persona auditor .github/` with `GH_TOKEN=$(gh auth token)` before pushing): every `actions/checkout` sets `persist-credentials: false`; nothing is cached between runs (no `actions/cache`, `package-manager-cache: false` on setup-node); each job asks only for the permissions it uses, with a comment on each, and a workflow grants `permissions: {}`; a job that reads a secret declares `environment: ENV1`; `${{ }}` values reach a `run:` script only through `env:`; every job has a `name:` equal to its check name, because the required checks are matched by name. No `zizmor.yml` and no `# zizmor: ignore` comments: the guard tests fail on them.
- The supported quick start for the published image is `python3 scripts/demo/run_demo.py --mode hub` (stdlib only on the host): it writes `.env` (keeping existing secrets, since a new `POSTGRES_PASSWORD` locks out an existing database), sets `EVIDENCELAB_VERSION`, adds the demo data source, downloads and processes the documents inside the image, rebuilds the UI and waits on `/api/health`. It checks Docker before asking anything. Before the pipeline it starts Postgres, Qdrant and the embedding server and shows the embedding server's log until all are healthy (a first start spent about 6 minutes loading the model with no output, which looked like a hang), then runs `alembic upgrade head`, because the API that normally migrates has not started yet and the pipeline logged a `user_activity` traceback per document. The pipeline's output goes through `run_streaming`, which prints a still-working line after 60 s of silence (converting one document was silent for 185 s). Keep it working when changing `docker-compose.hub.yml`. That file keeps Postgres and Qdrant in named volumes on purpose: on Docker Desktop for Mac a bind-mounted Postgres data folder failed with "wrong ownership" on first start, which leaves the cluster without its database permanently.
- The Docker Hub overviews are `docker/README.md` (`evidencelab`), `docker/README.qdrant.md` and `docker/README.embedding.md`, pasted into Docker Hub by hand as raw text (syncing needs a delete-scope token). Keep each identical to its page.
- User docs: `docs/admin/docker-images.md`. Release steps: CONTRIBUTING.md → Release Process.

## Commands

```bash
# Run locally (full stack)
docker compose up -d --build

# Production
docker compose -f docker-compose.prod.yml up -d --build

# Unit tests
pytest tests/unit/ -v
docker compose exec -T pipeline pytest tests/unit/ -v

# Frontend tests (Vitest), lint and production build
cd ui/frontend && npm test
cd ui/frontend && npm run lint
cd ui/frontend && npm run build   # type check, Vite build, copy-pdfjs, check-build
docker compose exec -e CI=true ui npm test

# Integration tests (requires full Docker stack)
docker compose exec -T pipeline pytest tests/integration -v -s

# Lint / format (all hooks)
pre-commit run --all-files

# Individual linters
black .
isort --profile black .
flake8 --max-line-length=100 --extend-ignore=E203,W503 .
mypy --ignore-missing-imports .  # scripts/ and alembic/ excluded (see .pre-commit-config.yaml)

# Code complexity check
python scripts/quality/code_metrics.py --fail-on-bad --skip-js-cognitive

# Database migrations
docker compose exec -T pipeline alembic upgrade head

# Security scans
bandit -r pipeline/ ui/backend/ mcp_server/ a2a_server/ scripts/ -ll   # what CI runs: fails on medium and above
python scripts/ci/pip_audit_gate.py -r requirements.txt   # what CI runs: fails on high and critical
cd ui/frontend && npm audit --audit-level=high

# Run pipeline on host (Mac/Linux, no Docker)
./scripts/pipeline/run_pipeline_host.sh [orchestrator-args]
# Requires: LibreOffice, Qdrant + Postgres running, .env with API keys
# Default: --data-source uneg --workers 7 --skip-download --skip-scan --recent-first

# Reset failed pipeline documents for reprocessing
python scripts/pipeline/reset_failed_statuses.py --data-source <name> [--dry-run]

# Database backup & restore
python scripts/sync/db/dump_postgres.py --data-source <name> [--prod]
python scripts/sync/db/dump_qdrant.py --data-source <name>
python scripts/sync/db/restore_postgres.py --source <path> [--clean]
python scripts/sync/db/restore_qdrant.py --source <path>

# Upload backups to remote (Azure, GCP, SCP)
python scripts/sync/db/sync_backup_to_remote.py \
  --source-qdrant <path> --source-postgres <path> --mode azure_storage
```

## Project Rules

### Git Commits
- **NEVER use `--no-verify` when committing.** If a pre-commit hook fails, ALWAYS fix the underlying issue (lint errors, formatting, complexity, etc.) before committing again. No exceptions.
- **NEVER commit directly to `main` or a `release-X.Y` patch branch.** All changes go on a feature branch and in via PR to `main`. No exceptions.
- Use Conventional Commits format: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, `perf:`, `ci:`, `build:`.

### Documentation
- **`docs/` is end-user documentation only.** Everything under it is published to users: `ui/frontend/public/docs/` is wiped and regenerated from `docs/` at every build by `copy-docs.js`. Anything written there will be lost on the next build.
- **`docs/docs.json` is the source of truth** for the docs sidebar. Add new pages here.
- **Links in `docs/` are relative to the markdown file, as GitHub renders them** (`pipeline-configuration.md`, `../overview/terms.md#content-policy`, `../images/x.png`, `../../scripts/x.sh`). NEVER link to an app route (`/terms`), root a path at `/docs/`, or pin a URL to a release tag. The viewer resolves relative links (`ui/frontend/src/utils/docLinks.ts`) and `docsLinksConvention.test.ts` fails on violations.
- **Every change a user or administrator sees ships with its docs in the same PR.** That covers screens and controls, settings, environment variables, `config.json` fields, API/MCP behaviour, deployment options and removed features. Before opening a PR, run the check in `.github/review/docs-check.md` on `git diff origin/main...HEAD` and add what it finds missing. The `docs-check` workflow runs the same check on every PR and fails when docs are missing; its `docs-fix` job then opens a PR into your branch with the missing docs written, for you to review and merge.
- **Plans, analyses and working notes do NOT go in `docs/` and are NOT committed.** Write them to an untracked `plan.md` at the repo root, show the plan to the user, and wait for approval before starting implementation. Never open a PR for a plan.

### Working Data Location
- **Local data, parsed output and database storage live outside the repo**, on a working disk of your choosing. Set the locations in `.env`: `DATA_MOUNT_PATH` (source documents and parsed output, mounted at `/app/data`), `DB_DATA_MOUNT` (Postgres and Qdrant storage), and `CACHE_MOUNT_PATH`. Never hardcode a path in code or docs — read it from the environment.
- **Use a filesystem with symlink and POSIX permission support** (APFS, ext4, xfs). ExFAT is a poor choice and has cost real time: macOS writes a `._*` sidecar beside every file (the scanner has to filter them), symlinks silently fail, database storage cannot hold correct permissions, and directory lookups degrade badly at scale — measured at 1.2–2.9 s per lookup in directories holding tens of thousands of entries.
- **Size it for the parsed output, not the source documents.** Parsing expands a corpus substantially: one data source held 17k source documents but 352 GB of parsed output, chunks, images and per-document vector backups.

### Database
- **NEVER run ad-hoc database commands** (ALTER, UPDATE, DELETE, DROP, etc.) unless explicitly requested by the user. All schema changes MUST go through Alembic migrations. All data fixes must be scripted and reviewed.
- **NEVER manually update `alembic_version`** or any Alembic internal tables. Direct `UPDATE alembic_version ...` only masks the underlying bug — it does not fix it. If a migration state is broken, diagnose the root cause and fix it properly: create a corrective migration, or surface the problem to the user so it can be resolved correctly.
- **NEVER rename a migration's `revision` ID after it has been applied to any environment.** Doing so breaks every existing DB that has the old ID stored. If a revision ID is wrong (e.g., too long for varchar(32)), fix it before the migration is ever run anywhere — not after.

### UI Style

- Use the shared `WanderingSpinner` when a page, panel, or dialog is waiting for data. Give it an accessible label describing what is loading. Use its compact size inside dialogs and small panels.
- **Never use side moustaches (left/side accent bars) on highlighted or active items** — e.g. `border-left` or inset box-shadow stripes on nav rows, list items, or cards. Indicate the active state with a background tint and/or type weight instead.
- **Review every UI change on a phone and a desktop before opening the PR.** Follow `.github/review/ux-review.md`: open each changed screen at 390×844 and 1440×900, take screenshots, and fix what it finds. The automatic review in CI is paused (no AI review credits); it lived inside `integration-tests`, which now runs only for releases, so it needs its own PR job before it is switched back on.
- **`tests/integration/test_ui_layout.py` measures the main screens at 390×844 and 1440×900 and fails the release's integration tests** (they don't run on PRs, so run it yourself before opening one) on sideways overflow or content cut off at the left edge, visible text under 12 px, axe-core serious or critical violations (contrast below WCAG AA, controls without names), controls under 24×24 px (WCAG 2.2 AA 2.5.8), and controls another element covers. Fix what it finds; never exempt an element or loosen a threshold. To run it against your own dev server: `UI_BASE_URL=http://localhost:3000 pytest --noconftest tests/integration/test_ui_layout.py` (the integration conftest otherwise insists on CI's Docker addresses).

### Code Quality
- **NEVER use `noqa`, `type: ignore`, or similar suppressions to bypass pre-commit hooks or linters.** Fix the actual issue instead. Only use suppressions if explicitly requested by the user.
- **NEVER suppress, demote, or hide type or lint errors in tooling or environment config either** — no `TSC_COMPILE_ON_ERROR`, `ESLINT_NO_DEV_ERRORS`, `DISABLE_ESLINT_PLUGIN`, closing a compile-error overlay and carrying on, or any equivalent, not even for a throwaway local dev server. Find the cause (a stale package, a wrong config) and fix that.
- **NEVER code fallbacks or graceful degradation unless explicitly requested.** If a dependency or feature is required, fail hard and loud. Silent fallbacks hide bugs.
- **NEVER install packages ad-hoc.** New dependencies MUST be added to `requirements.txt` (root) and/or `ui/backend/requirements.txt` so they are part of the build environment. Both CI and Docker must pick them up.
- **NEVER use deprecated APIs or methods.** Check library documentation for current recommended usage before implementing.

### Code Complexity
The pre-commit hook runs `scripts/quality/code_metrics.py --fail-on-bad` and will **block your commit** if any function or file exceeds these thresholds:

| Metric | Good | Okay | Bad (blocks commit) |
|--------|------|------|---------------------|
| Cyclomatic Complexity (CC) | 1–10 | 11–20 | **21+** |
| Cognitive Complexity (Cog) | 0–10 | 11–20 | **21+** |
| Maintainability Index (MI) | 20+ (A) | 10–19 (B) | **< 10 (C)** |

**If the code-metrics hook fails, refactor the offending code** — extract helper functions, simplify conditionals, reduce nesting. Do NOT bypass the hook. Run `python scripts/quality/code_metrics.py --fail-on-bad` locally to check before committing. Use `--skip-js-cognitive` if frontend Node deps aren't installed.

### Database
- **Use Alembic for all schema changes.** Migrations are sequentially numbered (e.g., `0019_create_api_keys_table`). Never modify the database schema directly.
- SQLAlchemy 2.0 style: use `Mapped` and `mapped_column`, not the old declarative style.
- UUID primary keys, `DateTime(timezone=True)` with UTC defaults, `JSONB` for flexible metadata.

### Verification
- **NEVER claim a task is done without actually testing it.** Run the code, check logs, verify the endpoint responds, confirm the UI renders correctly. If you can't test it, say so explicitly.

### Testing
- **All new features and functions MUST have associated unit tests.** Write tests in `tests/unit/` following existing patterns (pytest, mocking with `unittest.mock`).
- Test naming: `test_<subject>_<when>_<then>`. Class-based: `class Test*`.
- Use `@pytest.mark.unit` and `@pytest.mark.integration` markers.
- Target 90% coverage for new code.

## Security

Follow `SECURITY.md` protocols. Key rules:

### Input Validation
- **Path traversal protection** on file-serving endpoints: double URL decoding, null byte rejection, `Path.resolve()` canonicalization, `relative_to()` containment, explicit extension whitelist.
- **Data source validation**: always validate `data_source` against the whitelist from `config.json`. Never trust user input directly.
- **Request body size limits**: enforced at middleware (`MAX_REQUEST_BODY_BYTES`, default 2 MB). POST/PUT/PATCH only.
- **SQL**: always use parameterized queries (`%s` placeholders). Never interpolate user input into SQL strings via f-strings, `.format()`, or `%`. For dynamic SQL fragments that cannot be parameterized (e.g., `ORDER BY` columns, JSONB path expressions), use **whitelist dictionary lookups** that map user input to hardcoded SQL — never interpolate the input itself. See `_get_paginated_documents_impl()` for the canonical pattern.

### Secrets & Credentials
- **Never hardcode secrets.** Use environment variables exclusively.
- **Never commit secrets.** Pre-commit runs `detect-secrets` and `gitleaks` to catch them.
- `AUTH_SECRET_KEY` must be 32+ characters in production. Docker Compose uses `:?` to fail-fast if unset.
- Generate secrets with `openssl rand -hex 32`.

### Output & Error Handling
- **Production errors must never expose internals** — no stack traces, paths, or DB details. Return generic messages. Log full tracebacks server-side.
- `ValueError` returns generic message unless error matches a known-safe prefix (e.g., `"Invalid data_source:"`).

### CORS
- **NEVER use wildcard origins (`*`) or wildcard headers (`*`).** Always use explicit `CORS_ALLOWED_ORIGINS` and `CORS_ALLOWED_HEADERS`.

### Authentication (when `USER_MODULE` enabled)
- Tokens in httpOnly cookies only — **never localStorage** (XSS mitigation).
- CSRF: double-submit cookie pattern (`evidencelab_csrf` cookie + `X-CSRF-Token` header).
- Timing-safe comparison for credentials: `secrets.compare_digest()`.
- Password history enforcement, account lockout after N failures, email domain whitelist for registration.

### Dependency Advisories
- **A critical or high advisory must never reach `main`.** Every dependency and image scanner fails CI on critical and high findings: pip-audit (through `scripts/ci/pip_audit_gate.py`, which also fails on an advisory it can't find a rating for), Trivy on the API, web and six service images, npm audit of the Heatmapper app, and npm audit of the web app. `tests/unit/test_ci_scanners_block.py` fails if one goes back to only reporting. SECURITY.md's "Which checks block a merge" table must match.
- **A scanner that only reports is a defect, fixed at once.** Never add `|| true`, `continue-on-error`, `--exit-zero` or a "reports only" step, and never leave one in place. Until December 2026 the web app's npm audit only reported, and a critical advisory in plotly.js, a library shipped to every user, sat unread with an ordinary fix available.
- **Fix findings with real upgrades.** No npm `overrides` or `resolutions`, no `--force`, no audit exceptions or ignore-lists. If no fixed version exists upstream, stop and tell the user which advisory and package chain it is.
- **Read the scan before describing it.** Run the scanner and read each finding's package chain and fixed version before saying it "comes from" a package, "has no fix" or "is build-time only". Use `npm audit --package-lock-only --json` and `pip-audit -r requirements.txt` (never `npm install` on the host).
- **Run the audit when adding or upgrading a dependency.** A new critical or high finding blocks the change. A major upgrade that can change parsing, chunking or embeddings is compared before and after on real documents.

### Dangerous Functions
- **NEVER use** `eval()`, `exec()`, or `subprocess.run(shell=True)`.

### Security Headers
All responses include: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (restricts camera/mic/geo), and `Content-Security-Policy` (hash-based scripts, no `unsafe-inline`). Sensitive endpoints (`/auth/`, `/users/`) add `Cache-Control: no-store`.

### PR Security Checklist
Before submitting, verify: no hardcoded secrets, input validation in place, no dangerous functions (`eval`/`exec`/`shell=True`), pre-commit hooks pass (Bandit, Gitleaks, detect-secrets), no critical or high findings from pip-audit, npm audit, Trivy or CodeQL and no zizmor findings (they block the merge; see Dependency Advisories), file ops validate paths, CORS not using wildcards, error responses sanitized, rate limiting on new endpoints.

## Code Patterns

### Backend (FastAPI)
- Router-based organization: each domain gets its own `APIRouter` in `ui/backend/routes/`.
- Auth via `verify_api_key` dependency on endpoints. Auth mode is configurable: `off`, `on_passive`, `on_active`.
- Rate limiting via `slowapi` with `@limiter.limit()` decorators per endpoint.
- Data source validation: every endpoint validates `data_source` param against `config.json`. Invalid sources error early.
- Connection pooling: `get_db_for_source()` and `get_pg_for_source()` in `ui/backend/utils/app_state.py` cache DB clients per data source.
- Pydantic models for all request/response schemas with `.model_dump()`.
- Timing instrumentation: `t0 = time.time()` ... `logger.info("[TIMING] operation: %.3fs", t1 - t0)`.
- **NEVER run CPU-bound or blocking work synchronously on the event loop.** The API runs one uvicorn worker, so anything that blocks the loop (compression, big serialisation, file I/O, sync DB or HTTP calls, hashing, model inference) pauses every user's request, not just the caller's. Hand it to `run_in_threadpool()` (or a process pool for pure-Python CPU work that holds the GIL) and measure concurrent request latency before and after. Middleware counts too: response gzip measured 405 ms stalls for other users when done inline, 104 ms in the threadpool.
- **Endpoints return final, display-ready data, not raw data the UI must fix up.** Numbering, validation, deduplication, reconciliation and any derived value that is stored, logged, exported or checked elsewhere are computed here and stored, so the database, exports, logs and backend checks hold exactly what the user saw. Example: Brief citations are renumbered and stored by the API (`ui/backend/services/brief_citations.py`), never by the browser.

### Frontend (React/TypeScript)
- State management: React Context + custom hooks (no Redux). See `useAuth`, `useDrilldownTree`, `useActivityLogging`.
- Axios interceptors add `X-API-Key` and CSRF token headers; handle 401 retry.
- Auth cookies (`evidencelab_auth`, httpOnly) + CSRF double-submit pattern (`evidencelab_csrf`).
- Feature flags via `REACT_APP_*` env vars — **baked in at build time**, not runtime. Docker rebuild required to change.
- Config-driven: `ui/frontend/src/config.ts` reads all env vars.
- Types in `ui/frontend/src/types/` — `api.ts`, `documents.ts`, `auth.ts`.
- **No business logic in the UI unless the user asks for it.** The API returns data ready to display: computed, validated, numbered and reconciled. The frontend renders it and handles interaction state only (input, selection, open/closed, loading). Calculating, transforming, validating, deduplicating, renumbering or deriving any value that is stored, logged, exported or checked elsewhere belongs in the API, where every consumer gets the same answer. Logic that lives only in the UI makes the database, exports, logs and backend checks disagree with what users see. Example: Brief citation renumbering lived only in `briefCitations.ts`, so the stored brief, the Activity log and the citation check all used different numbers from the screen.

### Pipeline
- Orchestrator pattern: `PipelineOrchestrator` runs stages sequentially (parse, chunk, summarize, tag, index).
- Stage tracking: `make_stage(success=True/False, error=None, **metadata)` for progress reporting.
- Celery tasks in `pipeline/utilities/tasks.py` for async background processing.
- Run via CLI: `python -m pipeline.orchestrator --data-source <key>`.
- **Host execution**: `./scripts/pipeline/run_pipeline_host.sh` runs the pipeline natively (no Docker) using a local venv at `~/.venvs/evidencelab-ai`. Useful for Mac development — auto-detects LibreOffice, patches macOS-specific deps, waits for Qdrant.
- **Azure scaling**: `scripts/pipeline/azure/container-apps/` and `scripts/pipeline/azure/batch/` run partitioned pipeline jobs across multiple containers/VMs for large ingestions.

### Database Backup & Sync
- Scripts in `scripts/sync/db/` handle Postgres and Qdrant backup/restore.
- `dump_postgres.py` / `dump_qdrant.py` — create timestamped backups. Use `--prod` for production compose.
- `restore_postgres.py` — accepts `.dump`, `.zip`, or directory. `--clean` drops and recreates the DB.
- `restore_qdrant.py` — cold restore: stops Qdrant, unpacks snapshots, restarts, recreates indexes.
- `sync_backup_to_remote.py` — uploads backups to Azure Storage, GCP, or via SCP with SHA256 manifest.

## Gotchas

- `ui/frontend/public/docs/` is auto-generated — never edit files there directly.
- `Dockerfile` has two final targets: `runtime` (shipped, no browsers) and `test` (runtime + Chromium and Playwright's browser). The dev `docker-compose.yml`, CI integration tests and Demo E2E build `test`; prod compose, Azure scripts and the published image build `runtime`. Anything that drives a browser must use `test`.
- Migrations may import application code (`0036` imports `ui.backend`). `alembic.ini` sets `prepend_sys_path = %(here)s`, so `alembic upgrade` works from a host checkout without `PYTHONPATH`; keep it.
- Language filter requires a DB lookup: `_convert_language_to_doc_ids()` replaces language with doc_id filter because language isn't stored on chunks.
- API key caching: `get_active_key_hashes()` returns cached hashes — new keys won't work until cache expires.
- Search runs sync code in `run_in_threadpool()` to avoid blocking the async event loop.
- `api_key_verify.py` is extracted from `main.py` specifically to allow unit testing without loading heavy pipeline/embedding imports.
- PostgresClient uses mixins (`PostgresAdminMixin`, `PostgresDocMixin`, `PostgresChunkMixin`, `PostgresStatsMixin`) — look there for DB methods, not the base class.
- Heading normalization is lossy: `_normalize_heading_items()` flattens various formats (string/list/dict) into a list of strings.
- `code_metrics.py --fail-on-bad` runs in pre-commit — cognitive complexity > 20 will block your commit.
- The web app builds with Vite and tests with Vitest (no Create React App). `index.html` is at `ui/frontend/`, the build goes to `build/`, and `scripts/check-build.js` fails the build on an inline script, source map, inline font or `eval`, which the CSP would block, and on Node's `global`, which browsers lack (`vite.config.ts` replaces it with `globalThis`: plotly.js uses it, and without that the page stopped on load). The package is ES modules (`"type": "module"`), so the build scripts in `scripts/` use `import`, not `require`. Test mocks reset before each test (`mockReset` in `vitest.config.ts`), and a function a `beforeEach` returns is run as a cleanup, so give hooks a `{ }` body.
- The charts use `src/components/charts/Plot.tsx`, a plotly.js bundle with only the chart types the app draws; register a new type there. The full bundle's map charts call `eval`, which the CSP blocks.
- nginx proxies `/mcp/*` and `/a2a/*` with 300s timeouts and disabled buffering — required for streaming connections.
- The web pages have a strict Content-Security-Policy (`UI_CSP_POLICY`, filled in by `ui/frontend/render-nginx-conf.sh`): scripts and workers from the site only, plus Google Analytics. Never load a script, font or style from a CDN; bundle it (fonts come from `@fontsource`), or serve it from the site as `ui/frontend/scripts/copy-pdfjs.js` does for PDF.js (`/pdfjs/<version>/`, copied into `build/` by `postbuild` and served from `node_modules` by the development server, `scripts/dev-server.js`; `useWasm: false`). Don't copy vendor files into `public/` or `src/`: the code-metrics hook scans them and lizard crashes on minified PDF.js. A deployment that needs an outside asset sets `UI_CSP_POLICY`.
- Every service runs Evidence Lab's own build from `docker/<name>/`, never an upstream image by name (`tests/unit/test_service_images.py`). Qdrant can't skip a minor version when it opens its data: move it one minor version per release, with an upgrade note.
