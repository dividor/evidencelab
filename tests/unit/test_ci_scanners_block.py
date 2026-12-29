"""CI's security scanners fail the build when they find something.

From the first commit until December 2026, pip-audit, the Dockerfile linter
and the API image scan only reported: `|| true`, `continue-on-error` or an exit
code of 0 kept every finding from failing a run, and nobody read the logs. The
web app's npm audit only reported until the app moved from Create React App to
Vite. In December 2026 more turned up: a Bandit report that could not fail,
translation tests that failed on every pull request for weeks without anyone
seeing, the container scan and integration tests skipped on every Dependabot
pull request, and dependency files no scanner or Dependabot read. These tests
fail if any of that comes back.
"""

import fnmatch
import os
import re
import tomllib
from pathlib import Path

import pytest
import yaml

from scripts.ci.embedding_audit_requirements import without_local_versions

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
JOBS = yaml.safe_load(CI.read_text())["jobs"]
STEPS = {
    step["name"]: step
    for job in JOBS.values()
    for step in job.get("steps", [])
    if "name" in step
}

PIP_AUDIT = "Run pip-audit (fails on high and critical)"
PIP_AUDIT_GATE = "python scripts/ci/pip_audit_gate.py"
WEB_APP_AUDIT = "Audit the web app dependencies"
HEATMAPPER_AUDIT = "Audit the Heatmapper app dependencies"
UX_TOOL_AUDIT = "Audit the UX review tool's dependencies"
HADOLINT_STEPS = {
    "Run Hadolint on the Python image's Dockerfile": "Dockerfile",
    "Run Hadolint on the web image's Dockerfile": "ui/frontend/Dockerfile.prod",
    "Run Hadolint on the development web Dockerfile": "ui/frontend/Dockerfile",
}
# The one rule left off, for the Python image only (ci.yml explains why:
# pinned Debian package versions would block Debian's security fixes).
HADOLINT_IGNORED = {"Dockerfile": "DL3008"}
TRIVY_STEPS = [
    "Run Trivy on API image",
    "Run Trivy on UI image",
    "Run Trivy on the service image",
]
SERVICE_JOB = JOBS["service-images"]
SERVICE_STEPS = {s["name"]: s for s in SERVICE_JOB["steps"] if "name" in s}
SERVICE_HADOLINT = "Run Hadolint on the service image's Dockerfile"
SERVICE_DOCKERFILE = "docker/${{ matrix.image }}/Dockerfile"
# The Hadolint version each hadolint-action release runs (its Dockerfile's
# FROM line). The pre-commit hook must run the same version: in December 2026
# the hook ran 2.12.0 and CI 2.15.1, whose new rule DL3064 failed a pull
# request that had passed every local check. CI pins the action by commit,
# with the release in a comment that Dependabot updates with the commit.
HADOLINT_ACTION_VERSIONS = {"v3.5.0": "v2.15.1"}


def _assert_step_can_fail(step: dict) -> None:
    assert not step.get("continue-on-error"), step["name"]
    assert "|| true" not in step.get("run", ""), step["name"]
    assert "--exit-zero" not in step.get("run", ""), step["name"]


SKIPPED_DIRS = {".git", "node_modules", ".venv", "venv", "data", "__pycache__"}


def _tracked(pattern: str) -> list[str]:
    """Repository files matching ``pattern``, without git (the images have none)."""
    found = []
    for folder, dirs, files in os.walk(ROOT):
        # Leave out tool folders and separate repositories cloned inside this
        # one (pipeline/integration holds one in some checkouts).
        dirs[:] = [
            d
            for d in dirs
            if d not in SKIPPED_DIRS and not (Path(folder) / d / ".git").exists()
        ]
        for name in fnmatch.filter(files, pattern):
            found.append(str((Path(folder) / name).relative_to(ROOT)))
    return found


def test_pip_audit_when_read_then_fails_the_build_on_a_high_or_critical_advisory():
    from scripts.ci.pip_audit_gate import BLOCKING

    step = STEPS[PIP_AUDIT]
    _assert_step_can_fail(step)
    # Every audit runs through the gate, which fails on high and critical
    # advisories and on any it can't find a rating for. pip-audit on its own
    # fails on every advisory, so a moderate one with no fix blocked every
    # pull request for days in December 2026.
    audits = [line for line in step["run"].splitlines() if " -r " in line]
    assert len(audits) == 3
    assert all(line.startswith(PIP_AUDIT_GATE + " ") for line in audits)
    assert BLOCKING == ("HIGH", "CRITICAL")
    assert not any(
        "pip-audit" in s.get("run", "")
        for name, s in STEPS.items()
        if name != PIP_AUDIT
    )
    audited = set(re.findall(r"-r (\S+)", step["run"]))
    # The embedding server's list is audited through a copy without +cpu,
    # written by embedding_audit_requirements.py from the list itself.
    (convert,) = re.findall(
        r"embedding_audit_requirements\.py (\S+) (\S+)", step["run"]
    )
    source, copy = convert
    audited.remove(copy)
    audited.add(source)
    # Every requirements file in the repository, not a chosen few.
    assert audited == set(_tracked("*requirements*.txt"))


def test_pip_audit_when_read_then_embedding_server_audit_skips_no_package():
    # The embedding server's file is a complete list of exact versions, checked
    # as written. --strict fails the step when a package can't be looked up:
    # torch pinned as 2.15.0+cpu was skipped as "not found on PyPI", so CI
    # audits a copy with the +cpu label removed.
    lines = STEPS[PIP_AUDIT]["run"].splitlines()
    (convert,) = [line for line in lines if "embedding_audit_requirements.py" in line]
    assert convert.split()[2:] == [
        "docker/embedding/requirements.txt",
        '"$RUNNER_TEMP/embedding-requirements.txt"',
    ]
    (audit,) = [
        line
        for line in lines
        if line.startswith(PIP_AUDIT_GATE) and "embedding-requirements.txt" in line
    ]
    assert {"--no-deps", "--disable-pip", "--strict"} <= set(audit.split())
    pins = (ROOT / "docker" / "embedding" / "requirements.txt").read_text()
    assert re.search(r"^torch==[\d.]+\+cpu$", pins, re.MULTILINE)
    assert re.search(r"^torch==[\d.]+$", without_local_versions(pins), re.MULTILINE)


def test_npm_audit_when_read_then_web_app_audit_fails_on_high_or_critical():
    step = STEPS[WEB_APP_AUDIT]
    _assert_step_can_fail(step)
    assert step["working-directory"] == "ui/frontend"
    # High and critical, dev dependencies included: no --omit or --production
    # to leave the dev dependencies out.
    assert step["run"].split() == ["npm", "audit", "--audit-level=high"]


def test_npm_audit_when_read_then_heatmapper_audit_fails_on_high_or_critical():
    step = STEPS[HEATMAPPER_AUDIT]
    _assert_step_can_fail(step)
    assert step["run"].split() == [
        "npm",
        "audit",
        "--prefix",
        "mcp_server/resources/heatmap",
        "--audit-level=high",
    ]


def test_npm_audit_when_read_then_no_other_step_audits_only_to_report():
    audits = [
        name for name, step in STEPS.items() if "npm audit" in step.get("run", "")
    ]
    assert sorted(audits) == sorted([WEB_APP_AUDIT, HEATMAPPER_AUDIT, UX_TOOL_AUDIT])


def test_npm_audit_when_read_then_every_npm_app_is_audited():
    audited = {"ui/frontend"}
    for name in (HEATMAPPER_AUDIT, UX_TOOL_AUDIT):
        step = STEPS[name]
        _assert_step_can_fail(step)
        args = step["run"].split()
        assert args[-1] == "--audit-level=high"
        audited.add(args[args.index("--prefix") + 1])
    apps = {str(Path(lock).parent) for lock in _tracked("*package-lock.json")}
    assert audited == apps


def _dependabot_dirs(ecosystem: str) -> set[str]:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    return {
        directory.strip("/") or "."
        for update in config["updates"]
        if update["package-ecosystem"] == ecosystem
        for directory in update.get("directories", [update.get("directory")])
    }


def test_dependabot_when_read_then_watches_every_dependency_file():
    pip_dirs = {str(Path(f).parent) for f in _tracked("*requirements*.txt")}
    npm_dirs = {str(Path(f).parent) for f in _tracked("*package-lock.json")}
    docker_dirs = {str(Path(f).parent) for f in _tracked("*Dockerfile*")}
    assert pip_dirs <= _dependabot_dirs("pip")
    assert npm_dirs == _dependabot_dirs("npm")
    assert docker_dirs == _dependabot_dirs("docker")


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_when_read_then_no_step_hides_a_failure(workflow):
    text = workflow.read_text()
    for hiding in ("--exit-zero", "|| true", "soft_fail"):
        assert hiding not in text, f"{workflow.name}: {hiding}"


def test_ci_when_read_then_no_job_skips_dependabot():
    for name, job in JOBS.items():
        assert "dependabot" not in str(job.get("if", "")), name


def test_ci_when_read_then_failed_daily_scan_opens_an_issue():
    job = JOBS["scan-issue"]
    assert set(job["needs"]) == {
        "code-quality",
        "security-scan",
        "codeql",
        "container-scan",
        "service-images",
    }
    assert job["if"].startswith("always()")
    assert "scripts/ci/scan_issue.py failed" in job["steps"][-1]["run"]


@pytest.mark.parametrize("name", sorted(HADOLINT_STEPS))
def test_hadolint_when_read_then_lints_each_dockerfile_and_fails_on_findings(name):
    step = STEPS[name]
    _assert_step_can_fail(step)
    dockerfile = step["with"]["dockerfile"]
    assert dockerfile == HADOLINT_STEPS[name]
    assert step["with"].get("ignore") == HADOLINT_IGNORED.get(dockerfile)
    # The action's default threshold fails on every level, down to info.
    assert "failure-threshold" not in step["with"]


def _pre_commit_hadolint() -> tuple[dict, dict]:
    config = yaml.safe_load((CI.parents[2] / ".pre-commit-config.yaml").read_text())
    return next(
        (repo, hook)
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"].startswith("hadolint")
    )


def test_hadolint_when_read_then_pre_commit_skips_the_same_rules():
    _repo, hook = _pre_commit_hadolint()
    ignored = [arg for arg in hook["args"] if arg != "--ignore"]
    assert ignored == [HADOLINT_IGNORED["Dockerfile"]]


def test_hadolint_when_read_then_pre_commit_runs_the_version_ci_runs():
    releases = set(
        re.findall(r"uses: hadolint/hadolint-action@\w+ # (v[\d.]+)", CI.read_text())
    )
    assert len(releases) == 1, releases
    # A new action release needs its Hadolint version added above.
    version = HADOLINT_ACTION_VERSIONS[releases.pop()]
    repo, hook = _pre_commit_hadolint()
    assert repo["rev"] == version
    assert hook["entry"] == f"ghcr.io/hadolint/hadolint:{version} hadolint"


def test_hadolint_when_read_then_every_dockerfile_is_linted():
    root = CI.parents[2]
    dockerfiles = {
        str(path.relative_to(root))
        for path in root.glob("**/Dockerfile*")
        if path.is_file()
        and "node_modules" not in path.parts
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
    }
    service = {
        SERVICE_DOCKERFILE.replace("${{ matrix.image }}", image)
        for image in SERVICE_JOB["strategy"]["matrix"]["image"]
    }
    assert dockerfiles == set(HADOLINT_STEPS.values()) | service


def test_hadolint_when_read_then_lints_each_service_dockerfile():
    step = SERVICE_STEPS[SERVICE_HADOLINT]
    _assert_step_can_fail(step)
    assert step["with"]["dockerfile"] == SERVICE_DOCKERFILE
    # The same one rule as the Python image, for the same reason.
    assert step["with"]["ignore"] == HADOLINT_IGNORED["Dockerfile"]
    assert "failure-threshold" not in step["with"]


def test_service_images_when_read_then_every_folder_in_docker_is_built():
    folders = sorted(p.parent.name for p in (ROOT / "docker").glob("*/Dockerfile"))
    assert SERVICE_JOB["strategy"]["matrix"]["image"] == folders
    assert SERVICE_JOB["strategy"]["fail-fast"] is False
    build = SERVICE_STEPS["Build the service image for scanning"]
    trivy = SERVICE_STEPS["Run Trivy on the service image"]
    assert build["with"]["context"] == "docker/${{ matrix.image }}"
    assert trivy["with"]["image-ref"] == build["with"]["tags"]


@pytest.mark.parametrize("name", TRIVY_STEPS)
def test_trivy_when_read_then_fails_the_build_on_high_or_critical(name):
    step = STEPS[name]
    _assert_step_can_fail(step)
    assert step["with"]["exit-code"] == "1"
    assert step["with"]["severity"] == "CRITICAL,HIGH"


def test_trivy_when_read_then_only_web_image_counts_unfixed_findings():
    # The Debian base image alone carries high findings Debian has not fixed
    # (47 on 5 December 2026), so no Debian-based image passes a scan that
    # counts them. The same goes for the service images' upstream images.
    # The web image is Alpine-based and has none: it counts all.
    assert STEPS["Run Trivy on API image"]["with"]["ignore-unfixed"] is True
    assert STEPS["Run Trivy on the service image"]["with"]["ignore-unfixed"] is True
    assert "ignore-unfixed" not in STEPS["Run Trivy on UI image"]["with"]


BANDIT = "Run Bandit (fails on medium and high severity)"
# Every Python folder of the app. Until December 2026 CI scanned only the
# first two, at high severity, and kept the medium findings as a report.
BANDIT_FOLDERS = ["pipeline/", "ui/backend/", "mcp_server/", "a2a_server/", "scripts/"]


def _pre_commit_bandit() -> dict:
    config = yaml.safe_load((CI.parents[2] / ".pre-commit-config.yaml").read_text())
    return next(
        hook
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"] == "bandit"
    )


def test_bandit_when_read_then_ci_fails_on_medium_with_every_check_on():
    step = STEPS[BANDIT]
    _assert_step_can_fail(step)
    assert step["run"].split() == ["bandit", "-r", *BANDIT_FOLDERS, "-ll"]


def test_bandit_when_read_then_no_step_runs_it_only_to_report():
    scans = [name for name, step in STEPS.items() if "bandit" in step.get("run", "")]
    assert scans == [BANDIT]


def test_bandit_when_read_then_pre_commit_skips_no_check_or_file():
    hook = _pre_commit_bandit()
    assert hook["args"] == ["-ll", "--ignore-nosec"]
    assert "exclude" not in hook
    assert "files" not in hook


def test_gitleaks_when_read_then_ci_runs_the_default_rules_with_no_allowlist():
    # Until December 2026 gitleaks.toml held only an allowlist, so CI's
    # Gitleaks step loaded no rules and could never fail.
    step = STEPS["Run Gitleaks"]
    _assert_step_can_fail(step)
    config_file = ROOT / step["env"]["GITLEAKS_CONFIG"]
    config = tomllib.loads(config_file.read_text())
    assert config["extend"]["useDefault"] is True
    assert "allowlist" not in config and "allowlists" not in config
    assert "rules" not in config


def test_gitleaks_when_read_then_ignored_findings_are_single_fingerprints():
    # Known non-secrets are recorded one finding at a time: file:rule:line,
    # or commit:file:rule:line for a past commit. Never a folder or pattern.
    entries = [
        line
        for line in (ROOT / ".gitleaksignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert entries
    for entry in entries:
        parts = entry.split(":")
        assert len(parts) in (3, 4), entry
        assert parts[-1].isdigit(), entry
        assert "*" not in entry, entry


ZIZMOR = "Run zizmor on the workflows (fails on any finding)"


def test_zizmor_when_read_then_every_audit_runs_and_any_finding_fails():
    step = STEPS[ZIZMOR]
    _assert_step_can_fail(step)
    assert step["run"] == "zizmor --persona auditor --format plain .github/"
    # Its online audits (actions with known vulnerabilities, impostor commits)
    # need a token; without one zizmor skips them.
    assert step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    # It runs in security-scan, so the daily scan runs it too.
    assert ZIZMOR in [s.get("name") for s in JOBS["security-scan"]["steps"]]


def test_zizmor_when_read_then_no_finding_is_switched_off():
    # zizmor reads ignore rules from zizmor.yml or .github/zizmor.yml, and from
    # "# zizmor: ignore[...]" comments. None may exist.
    assert not (ROOT / "zizmor.yml").exists()
    assert not (ROOT / ".github" / "zizmor.yml").exists()
    for workflow in WORKFLOWS:
        assert "zizmor:" not in workflow.read_text(), workflow.name
    assert "zizmor:" not in (ROOT / ".github" / "dependabot.yml").read_text()


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_when_read_then_no_checkout_keeps_the_token(workflow):
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    for name, job in jobs.items():
        for step in job.get("steps", []):
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, name


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_when_read_then_nothing_is_cached_between_runs(workflow):
    # A cache written by one run is read by the next, a release's included, so
    # a poisoned cache would reach what the release builds.
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    for name, job in jobs.items():
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            assert not uses.startswith("actions/cache"), name
            if uses.startswith("actions/setup-node@"):
                assert step["with"]["package-manager-cache"] is False, name
                assert "cache" not in step["with"], name
            if uses.startswith("actions/setup-python@"):
                assert "cache" not in step.get("with", {}), name


def test_codeql_when_read_then_every_language_is_analysed_and_findings_fail():
    job = JOBS["codeql"]
    assert set(job["strategy"]["matrix"]["language"]) == {
        "python",
        "javascript-typescript",
        "actions",
    }
    steps = {s.get("name", s.get("uses", "")): s for s in job["steps"]}
    init = next(s for s in job["steps"] if "codeql-action/init@" in s.get("uses", ""))
    assert init["with"]["queries"] == "security-extended"
    gate = steps["Fail on high and critical CodeQL findings"]
    _assert_step_can_fail(gate)
    assert gate["run"] == "python3 scripts/ci/codeql_gate.py codeql-results"


def test_codeql_when_read_then_only_the_owners_three_exceptions_are_accepted():
    # The repository's owner accepted these on 17 December 2026: each checks a
    # random key made in Admin > API Keys against its SHA-256 fingerprint, and
    # a slow hash would stop every existing key from working. Changing this
    # list needs the owner's decision, so this test names it in full.
    from scripts.ci.codeql_gate import ACCEPTED

    assert [(entry.rule, entry.path) for entry in ACCEPTED] == [
        ("py/weak-sensitive-data-hashing", "ui/backend/auth/api_key_verify.py"),
        ("py/weak-sensitive-data-hashing", "ui/backend/auth/active_auth.py"),
        ("py/weak-sensitive-data-hashing", "mcp_server/auth.py"),
    ]
    assert all(entry.reason for entry in ACCEPTED)


def test_codeql_when_read_then_pull_requests_are_checked_in_full():
    # By default CodeQL reports only on a pull request's changed lines, so its
    # check passed while main failed on the same code (6-16 December 2026).
    assert JOBS["codeql"]["env"]["CODEQL_ACTION_DIFF_INFORMED_QUERIES"] == "false"


def test_publishing_when_read_then_no_image_is_named_before_ci_passed():
    """Deployments follow the image named ``main``. Until December 2026 it was
    published whether or not the commit's CI passed."""
    jobs = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "publish-images.yml").read_text()
    )["jobs"]
    waits = {
        "merge": "Wait for this commit's CI and check it passed",
        "release": "Wait for the release tests and check they passed",
    }
    naming = [
        (job_name, index)
        for job_name, job in jobs.items()
        for index, step in enumerate(job["steps"])
        if "imagetools create" in step.get("run", "")
    ]
    assert {job_name for job_name, _ in naming} == set(waits)
    for job_name, index in naming:
        steps = jobs[job_name]["steps"]
        wait = next(i for i, s in enumerate(steps) if s.get("name") == waits[job_name])
        assert wait < index
        _assert_step_can_fail(steps[wait])
        assert "if" not in steps[wait]
        assert "scripts/release/wait_for_runs.sh" in steps[wait]["run"]
        for step in steps[wait + 1 : index + 1]:
            assert "always()" not in step.get("if", ""), step["name"]
