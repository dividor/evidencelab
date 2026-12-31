"""The Python dependency check fails only on high and critical advisories.

``scripts/ci/pip_audit_gate.py`` runs pip-audit and fails the build on a high
or critical advisory, as npm audit, Trivy and the CodeQL gate do. Until
December 2026 CI failed on every advisory, so one moderate advisory with no
fixed version (Pillow 13.0.0) blocked every pull request for days.
"""

import json
import subprocess
from pathlib import Path

import pytest

from scripts.ci import pip_audit_gate
from scripts.ci.pip_audit_gate import BLOCKING, fetch_osv, github_severity, main

pytestmark = pytest.mark.unit

PILLOW = {
    "name": "pillow",
    "version": "13.0.0",
    "vulns": [
        {
            "id": "CVE-2026-137940",
            "fix_versions": [],
            "aliases": ["GHSA-rr9w-vmjp-9cg9"],
            "description": "ImageMath divide by -1",
        }
    ],
}
TRANSFORMERS = {
    "name": "transformers",
    "version": "5.24.1",
    "vulns": [
        {
            "id": "CVE-2026-145808",
            "fix_versions": ["5.25.0"],
            "aliases": ["GHSA-p9cj-vqc4-6qf6"],
            "description": "serve command loads any model",
        }
    ],
}
CLEAN = {"name": "requests", "version": "2.34.2", "vulns": []}

# OSV's records as it serves them: the GHSA record carries GitHub's rating,
# the CVE record only lists the GHSA ID as an alias.
OSV = {
    "GHSA-rr9w-vmjp-9cg9": {
        "id": "GHSA-rr9w-vmjp-9cg9",
        "aliases": ["CVE-2026-137940"],
        "database_specific": {"severity": "MODERATE", "github_reviewed": True},
    },
    "GHSA-p9cj-vqc4-6qf6": {
        "id": "GHSA-p9cj-vqc4-6qf6",
        "aliases": ["CVE-2026-145808"],
        "database_specific": {"severity": "HIGH", "github_reviewed": True},
    },
    "CVE-2026-145808": {
        "id": "CVE-2026-145808",
        "aliases": ["GHSA-p9cj-vqc4-6qf6"],
        "database_specific": {"cwe_ids": ["CWE-863"]},
    },
}


def _fake_osv(records: dict):
    asked = []

    def fetch(advisory_id):
        asked.append(advisory_id)
        return records.get(advisory_id)

    fetch.asked = asked
    return fetch


def _fake_pip_audit(dependencies, returncode=None, write=True, stderr=""):
    """A stand-in for pip-audit that writes the report it is given."""
    calls = []

    def run(command):
        calls.append(command)
        if write:
            out = Path(command[command.index("--output") + 1])
            out.write_text(json.dumps({"dependencies": dependencies, "fixes": []}))
        found = any(dep.get("vulns") for dep in dependencies)
        code = returncode if returncode is not None else int(found)
        return subprocess.CompletedProcess(command, code, "", stderr)

    run.calls = calls
    return run


def test_blocking_when_read_then_high_and_critical_only():
    assert BLOCKING == ("HIGH", "CRITICAL")


def test_main_when_only_a_moderate_advisory_then_passes_and_lists_it(capsys):
    code = main(
        ["-r", "requirements.txt"], _fake_pip_audit([PILLOW, CLEAN]), _fake_osv(OSV)
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "pillow 13.0.0: CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9, moderate" in out
    assert "no fixed version yet" in out
    assert "doesn't fail the build" in out
    assert "::error::" not in out


def test_main_when_a_high_advisory_then_fails_and_names_it(capsys):
    code = main(
        ["-r", "requirements.txt"],
        _fake_pip_audit([PILLOW, TRANSFORMERS]),
        _fake_osv(OSV),
    )
    out = capsys.readouterr().out
    assert code == 1
    assert (
        "::error::transformers 5.24.1: CVE-2026-145808 / GHSA-p9cj-vqc4-6qf6, "
        "high, fixed in: 5.25.0" in out
    )
    assert "2 advisories found, 1 high, critical or without a rating." in out


def test_main_when_a_critical_advisory_then_fails():
    records = {
        "GHSA-aaaa-bbbb-cccc": {
            "id": "GHSA-aaaa-bbbb-cccc",
            "database_specific": {"severity": "CRITICAL"},
        }
    }
    dep = {
        "name": "lxml",
        "version": "6.0.0",
        "vulns": [{"id": "GHSA-aaaa-bbbb-cccc", "fix_versions": ["6.0.1"]}],
    }
    assert main([], _fake_pip_audit([dep]), _fake_osv(records)) == 1


def test_main_when_no_rating_can_be_found_then_fails(capsys):
    dep = {
        "name": "somepkg",
        "version": "1.0",
        "vulns": [{"id": "PYSEC-2026-1", "fix_versions": ["1.1"], "aliases": []}],
    }
    code = main([], _fake_pip_audit([dep]), _fake_osv({}))
    out = capsys.readouterr().out
    assert code == 1
    assert "::error::somepkg 1.0: PYSEC-2026-1, severity not found" in out


def test_main_when_nothing_found_then_passes(capsys):
    assert main([], _fake_pip_audit([CLEAN]), _fake_osv(OSV)) == 0
    assert "0 advisories found" in capsys.readouterr().out


def test_main_when_pip_audit_writes_no_report_then_fails(capsys):
    run = _fake_pip_audit([], returncode=1, write=False, stderr="resolution failed\n")
    assert main(["-r", "requirements.txt"], run, _fake_osv(OSV)) == 1
    captured = capsys.readouterr()
    assert "::error::pip-audit wrote no report (exit code 1)" in captured.out
    assert "resolution failed" in captured.err


def test_main_when_pip_audit_fails_without_an_advisory_then_fails(capsys):
    # With --strict, a package pip-audit can't look up fails the run.
    run = _fake_pip_audit([CLEAN], returncode=1)
    assert main(["--strict"], run, _fake_osv(OSV)) == 1
    assert "without finding an advisory" in capsys.readouterr().out


def test_main_when_a_package_is_skipped_then_says_so(capsys):
    skipped = {"name": "torch", "version": "2.16.0+cpu", "skip_reason": "not on PyPI"}
    assert main([], _fake_pip_audit([skipped]), _fake_osv(OSV)) == 0
    assert "Not checked: torch: not on PyPI" in capsys.readouterr().out


def test_run_pip_audit_when_called_then_passes_the_arguments_and_asks_for_json():
    run = _fake_pip_audit([CLEAN])
    main(["-r", "a.txt", "--no-deps", "--strict"], run, _fake_osv(OSV))
    (command,) = run.calls
    assert command[1:3] == ["-m", "pip_audit"]
    assert command[3:7] == ["-r", "a.txt", "--no-deps", "--strict"]
    assert command[7:10] == ["--format", "json", "--output"]


def test_github_severity_when_named_by_cve_then_reads_the_ghsa_record():
    fetch = _fake_osv(OSV)
    assert github_severity(["CVE-2026-145808"], fetch) == "HIGH"
    assert fetch.asked == ["CVE-2026-145808", "GHSA-p9cj-vqc4-6qf6"]


def test_github_severity_when_ghsa_is_an_alias_then_asks_for_it_first():
    fetch = _fake_osv(OSV)
    assert github_severity(["CVE-2026-137940", "GHSA-rr9w-vmjp-9cg9"], fetch) == (
        "MODERATE"
    )
    assert fetch.asked == ["GHSA-rr9w-vmjp-9cg9"]


def test_github_severity_when_only_a_cve_record_rates_it_then_none():
    # Only GitHub's rating counts; a CVE record's own fields don't.
    records = {"CVE-1": {"id": "CVE-1", "database_specific": {"severity": "LOW"}}}
    assert github_severity(["CVE-1"], _fake_osv(records)) is None


def test_fetch_osv_when_id_is_not_an_advisory_id_then_refuses():
    with pytest.raises(ValueError):
        fetch_osv("../v1/query")


class _Response:
    def __init__(self, status, body=b""):
        self.status = status
        self._body = body

    def read(self):
        return self._body


class _Connection:
    """Answers each request with the next of ``answers``."""

    def __init__(self, answers):
        self.answers = answers
        self.paths = []

    def __call__(self, host, timeout):
        assert host == "api.osv.dev"
        return self

    def request(self, method, path):
        assert method == "GET"
        self.paths.append(path)

    def getresponse(self):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


def test_fetch_osv_when_found_then_returns_the_record(monkeypatch):
    connection = _Connection([_Response(200, json.dumps(OSV["CVE-2026-145808"]))])
    monkeypatch.setattr(pip_audit_gate.http.client, "HTTPSConnection", connection)
    assert fetch_osv("CVE-2026-145808")["aliases"] == ["GHSA-p9cj-vqc4-6qf6"]
    assert connection.paths == ["/v1/vulns/CVE-2026-145808"]


def test_fetch_osv_when_unknown_then_none(monkeypatch):
    connection = _Connection([_Response(404)])
    monkeypatch.setattr(pip_audit_gate.http.client, "HTTPSConnection", connection)
    assert fetch_osv("PYSEC-2026-1") is None


def test_fetch_osv_when_osv_fails_three_times_then_raises(monkeypatch):
    connection = _Connection([OSError("reset"), _Response(503), OSError("reset")])
    monkeypatch.setattr(pip_audit_gate.http.client, "HTTPSConnection", connection)
    monkeypatch.setattr(pip_audit_gate.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="Could not read GHSA-x from OSV"):
        fetch_osv("GHSA-x")
    assert len(connection.paths) == 3


def test_fetch_osv_when_a_retry_succeeds_then_returns_the_record(monkeypatch):
    connection = _Connection(
        [OSError("reset"), _Response(200, json.dumps(OSV["GHSA-p9cj-vqc4-6qf6"]))]
    )
    monkeypatch.setattr(pip_audit_gate.http.client, "HTTPSConnection", connection)
    monkeypatch.setattr(pip_audit_gate.time, "sleep", lambda seconds: None)
    assert fetch_osv("GHSA-p9cj-vqc4-6qf6")["database_specific"]["severity"] == "HIGH"
