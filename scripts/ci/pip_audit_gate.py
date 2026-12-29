"""Fail CI when pip-audit finds a high or critical advisory.

pip-audit fails on every advisory it finds, whatever its severity, and has no
option to fail only above a level. Until December 2026 CI ran it that way. From
22 December 2026 a moderate advisory with no fixed version (Pillow 13.0.0,
GHSA-rr9w-vmjp-9cg9) failed every pull request and every daily scan, while npm
audit, Trivy and the CodeQL gate fail only on high and critical findings.

This script runs pip-audit with the arguments it is given and reads its JSON
report. For each advisory it looks up GitHub's severity rating in the OSV
database (https://osv.dev), which holds GitHub's reviewed advisories. It lists
every advisory in the log and fails when one is high or critical, the same line
the other scanners draw. It also fails when:

- pip-audit fails for a reason other than finding advisories, or writes no
  report;
- an advisory's severity can't be found, because an unrated advisory could be
  critical;
- OSV can't be reached after three tries.

Usage (in the workflow, from the repository's root):
``pip_audit_gate.py <pip-audit arguments>``
"""

from __future__ import annotations

import http.client
import json
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

# GitHub's ratings, as OSV stores them, that fail the build.
BLOCKING = ("HIGH", "CRITICAL")
OSV_HOST = "api.osv.dev"
ATTEMPTS = 3
# Advisory IDs look like GHSA-rr9w-vmjp-9cg9, CVE-2026-137940 or
# PYSEC-2024-12. Anything else is refused before it reaches a URL.
_ADVISORY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

Fetch = Callable[[str], Optional[dict]]
Run = Callable[[list], "subprocess.CompletedProcess[str]"]


class AuditFailed(Exception):
    """pip-audit didn't produce a report this script can trust."""


@dataclass(frozen=True)
class Finding:
    """One advisory against one installed package."""

    package: str
    version: str
    advisory: str
    aliases: tuple[str, ...]
    fix_versions: tuple[str, ...]
    severity: Optional[str]

    @property
    def blocks(self) -> bool:
        """High, critical, or a severity nobody could find."""
        return self.severity is None or self.severity in BLOCKING

    def describe(self) -> str:
        names = " / ".join((self.advisory, *self.aliases))
        severity = self.severity.lower() if self.severity else "severity not found"
        fixed = ", ".join(self.fix_versions) or "no fixed version yet"
        return f"{self.package} {self.version}: {names}, {severity}, fixed in: {fixed}"


def fetch_osv(advisory_id: str) -> Optional[dict]:
    """OSV's record for ``advisory_id``, or None when OSV has no such record."""
    if not _ADVISORY_ID.match(advisory_id):
        raise ValueError(f"Not an advisory ID: {advisory_id!r}")
    problem = "no answer"
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(2**attempt)
        connection = http.client.HTTPSConnection(OSV_HOST, timeout=30)
        try:
            connection.request("GET", f"/v1/vulns/{advisory_id}")
            response = connection.getresponse()
            body = response.read()
        except OSError as error:
            problem = str(error)
            continue
        finally:
            connection.close()
        if response.status == 404:
            return None
        if response.status == 200:
            return json.loads(body)
        problem = f"HTTP {response.status}"
    raise RuntimeError(f"Could not read {advisory_id} from OSV: {problem}")


def github_severity(ids: Iterable[str], fetch: Fetch) -> Optional[str]:
    """GitHub's rating of the advisory known by any of ``ids``, if OSV has one.

    pip-audit often names an advisory by its CVE or PYSEC ID. GitHub's rating
    is on the GHSA record, so the IDs each record lists as aliases are followed
    too, GHSA IDs first.
    """
    queue = sorted(set(ids), key=lambda advisory: not advisory.startswith("GHSA-"))
    seen: set[str] = set()
    while queue:
        advisory_id = queue.pop(0)
        if advisory_id in seen:
            continue
        seen.add(advisory_id)
        record = fetch(advisory_id)
        if record is None:
            continue
        rating = (record.get("database_specific") or {}).get("severity")
        if str(record.get("id", advisory_id)).startswith("GHSA-") and rating:
            return str(rating).upper()
        queue.extend(alias for alias in record.get("aliases", []) if alias not in seen)
    return None


def _run(command: list) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(command, capture_output=True, text=True, check=False)


def run_pip_audit(args: list[str], run: Run = _run) -> dict:
    """Run pip-audit with ``args`` and return its JSON report."""
    with tempfile.TemporaryDirectory() as folder:
        report_file = Path(folder) / "pip-audit.json"
        result = run(
            [
                sys.executable,
                "-m",
                "pip_audit",
                *args,
                "--format",
                "json",
                "--output",
                str(report_file),
            ]
        )
        text = report_file.read_text() if report_file.exists() else ""
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    if not text.strip():
        raise AuditFailed(f"pip-audit wrote no report (exit code {result.returncode})")
    report = json.loads(text)
    found = any(dep.get("vulns") for dep in report.get("dependencies", []))
    if result.returncode != 0 and not found:
        raise AuditFailed(
            f"pip-audit failed (exit code {result.returncode}) without finding an advisory"
        )
    return report


def findings(report: dict, fetch: Fetch) -> list[Finding]:
    """Every advisory in a pip-audit report, with GitHub's rating of each."""
    found = []
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            aliases = tuple(vuln.get("aliases", []))
            found.append(
                Finding(
                    package=dep["name"],
                    version=dep["version"],
                    advisory=vuln["id"],
                    aliases=aliases,
                    fix_versions=tuple(vuln.get("fix_versions", [])),
                    severity=github_severity((vuln["id"], *aliases), fetch),
                )
            )
    return found


def main(argv: list[str], run: Run = _run, fetch: Fetch = fetch_osv) -> int:
    try:
        report = run_pip_audit(argv, run)
    except AuditFailed as error:
        print(f"::error::{error}")
        return 1
    for dep in report.get("dependencies", []):
        if dep.get("skip_reason"):
            print(f"Not checked: {dep['name']}: {dep['skip_reason']}")
    found = findings(report, fetch)
    blocking = [finding for finding in found if finding.blocks]
    for finding in found:
        if finding.blocks:
            print(f"::error::{finding.describe()}")
        else:
            print(f"{finding.describe()}. Below high, so it doesn't fail the build.")
    print(
        f"{len(found)} advisories found, {len(blocking)} high, critical "
        "or without a rating."
    )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
