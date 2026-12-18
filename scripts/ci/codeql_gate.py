"""Fail CI when CodeQL finds a high or critical security problem.

CodeQL (GitHub's code analysis) writes its findings as SARIF files and uploads
them to the repository's Security tab, but the analysis step itself passes
whatever it finds. This script reads those files, lists every finding in the
log, and fails when one is high or critical: a ``security-severity`` score of
7.0 or more, the same line the other scanners draw.

``ACCEPTED`` below lists the only findings that don't fail it, each with the
line of code it is about and the reason. The gate fails if one of them no
longer matches a finding, so an exception can't outlive the code it was for.

Usage (in the workflow, from the repository's root):
``codeql_gate.py <folder with .sarif files>``
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

# GitHub's bands for security-severity: 9.0 and up is critical, 7.0 up to 9.0
# high, 4.0 up to 7.0 medium, below that low.
HIGH = 7.0
CRITICAL = 9.0
MEDIUM = 4.0


@dataclass(frozen=True)
class Accepted:
    """A high finding the repository's owner has accepted, with the reason.

    It matches a finding of ``rule`` in ``path`` whose line of code reads
    ``code`` (spaces at either end aside), wherever that line moves to.
    """

    rule: str
    path: str
    code: str
    reason: str


_MANAGED_KEY_REASON = (
    "Checks a key made in Admin > API Keys against the SHA-256 fingerprints "
    "the database holds. CodeQL treats every API key as a password, which "
    "needs a slow hash. These keys are 256 random bits made by "
    "ui/backend/routes/api_keys.py, so SHA-256 is safe for them. A slow hash "
    "would stop every existing key from working, because only fingerprints "
    "are stored. Accepted by the repository's owner on 17 December 2026."
)

# Never add to this list without the repository owner's decision.
# tests/unit/test_ci_scanners_block.py fails if it changes.
ACCEPTED = (
    Accepted(
        rule="py/weak-sensitive-data-hashing",
        path="ui/backend/auth/api_key_verify.py",
        code="key_hash = hashlib.sha256(api_key.encode()).hexdigest()",
        reason=_MANAGED_KEY_REASON,
    ),
    Accepted(
        rule="py/weak-sensitive-data-hashing",
        path="ui/backend/auth/active_auth.py",
        code="key_hash = hashlib.sha256(header_key.encode()).hexdigest()",
        reason=_MANAGED_KEY_REASON,
    ),
    Accepted(
        rule="py/weak-sensitive-data-hashing",
        path="mcp_server/auth.py",
        code="key_hash = hashlib.sha256(key.encode()).hexdigest()",
        reason=_MANAGED_KEY_REASON,
    ),
)


@dataclass(frozen=True)
class Finding:
    """One CodeQL result, with the facts a person needs to find it."""

    rule: str
    score: float | None
    path: str
    line: int
    message: str

    @property
    def band(self) -> str:
        """GitHub's name for the score: critical, high, medium, low or none."""
        if self.score is None:
            return "none"
        if self.score >= CRITICAL:
            return "critical"
        if self.score >= HIGH:
            return "high"
        if self.score >= MEDIUM:
            return "medium"
        return "low"

    @property
    def blocks(self) -> bool:
        """Whether this finding fails the build."""
        return self.score is not None and self.score >= HIGH


def _source_line(root: Path, path: str, line: int) -> str:
    """The line of code a finding points at, without spaces at either end."""
    try:
        lines = (root / path).read_text().splitlines()
    except OSError:
        return ""
    return lines[line - 1].strip() if 0 < line <= len(lines) else ""


def accepted_for(finding: Finding, root: Path) -> Accepted | None:
    """The entry of ``ACCEPTED`` that covers this finding, if one does."""
    code = _source_line(root, finding.path, finding.line)
    return next(
        (
            entry
            for entry in ACCEPTED
            if entry.rule == finding.rule
            and entry.path == finding.path
            and entry.code == code
        ),
        None,
    )


def rules_run(sarif: dict) -> set[str]:
    """Every rule the analysis ran, whether or not it found anything. CodeQL
    lists them all, so each language's job knows which exceptions are its own."""
    rules: set[str] = set()
    for run in sarif.get("runs", []):
        rules |= set(_rule_scores(run))
    return rules


def _rule_scores(run: dict) -> dict[str, float | None]:
    """Each rule's security-severity score, from the run's rule list."""
    scores: dict[str, float | None] = {}
    rules = run.get("tool", {}).get("driver", {}).get("rules", [])
    for extension in run.get("tool", {}).get("extensions", []):
        rules = rules + extension.get("rules", [])
    for rule in rules:
        raw = rule.get("properties", {}).get("security-severity")
        scores[rule["id"]] = float(raw) if raw is not None else None
    return scores


def _location(result: dict) -> tuple[str, int]:
    """The file and line a result points at."""
    locations = result.get("locations") or [{}]
    physical = locations[0].get("physicalLocation", {})
    path = physical.get("artifactLocation", {}).get("uri", "?")
    line = physical.get("region", {}).get("startLine", 0)
    return path, line


def read_findings(sarif: dict) -> list[Finding]:
    """Every result in one SARIF document."""
    findings = []
    for run in sarif.get("runs", []):
        scores = _rule_scores(run)
        for result in run.get("results", []):
            rule = result.get("ruleId", "?")
            path, line = _location(result)
            message = result.get("message", {}).get("text", "").splitlines()[0:1]
            findings.append(
                Finding(
                    rule=rule,
                    score=scores.get(rule),
                    path=path,
                    line=line,
                    message=message[0] if message else "",
                )
            )
    return findings


def _print_finding(finding: Finding, accepted: Accepted | None) -> None:
    score = "-" if finding.score is None else f"{finding.score:.1f}"
    print(
        f"{finding.band} ({score}) {finding.rule} "
        f"{finding.path}:{finding.line} {finding.message}"
    )
    if accepted is not None:
        print(f"  accepted: {accepted.reason}")


def _unused(findings: list[Finding], rules: set[str], root: Path) -> list[Accepted]:
    """Entries of ``ACCEPTED`` whose rule ran but that matched no finding."""
    used = {accepted_for(f, root) for f in findings}
    return [e for e in ACCEPTED if e.rule in rules and e not in used]


def main(argv: list[str], root: Path | None = None) -> int:
    """List the findings in every .sarif file under argv[0]; 1 if any blocks.

    ``root`` is the checkout the findings' paths are relative to: the
    current folder unless given.
    """
    if len(argv) != 1:
        print("usage: codeql_gate.py <folder with .sarif files>", file=sys.stderr)
        return 2
    root = root or Path.cwd()
    files = sorted(Path(argv[0]).glob("**/*.sarif"))
    if not files:
        print(f"error: no .sarif files under {argv[0]}", file=sys.stderr)
        return 2
    documents = [json.loads(path.read_text()) for path in files]
    findings = [f for sarif in documents for f in read_findings(sarif)]
    rules = set().union(*(rules_run(sarif) for sarif in documents))
    blocking = []
    accepted_count = 0
    for finding in sorted(findings, key=lambda f: (-(f.score or 0), f.path, f.line)):
        accepted = accepted_for(finding, root) if finding.blocks else None
        _print_finding(finding, accepted)
        if accepted is not None:
            accepted_count += 1
        elif finding.blocks:
            blocking.append(finding)
    unused = _unused(findings, rules, root)
    for entry in unused:
        print(
            f"error: the accepted finding {entry.rule} in {entry.path} "
            f"({entry.code}) no longer matches a finding: remove it from ACCEPTED"
        )
    print(
        f"{len(findings)} findings, {len(blocking)} high or critical, "
        f"{accepted_count} accepted "
        f"(in {len(files)} file{'s' if len(files) != 1 else ''})"
    )
    return 1 if blocking or unused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
