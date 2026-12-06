"""Fail CI when CodeQL finds a high or critical security problem.

CodeQL (GitHub's code analysis) writes its findings as SARIF files and uploads
them to the repository's Security tab, but the analysis step itself passes
whatever it finds. This script reads those files, lists every finding in the
log, and fails when one is high or critical: a ``security-severity`` score of
7.0 or more, the same line the other scanners draw.

Usage (in the workflow): ``codeql_gate.py <folder with .sarif files>``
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


def main(argv: list[str]) -> int:
    """List the findings in every .sarif file under argv[0]; 1 if any blocks."""
    if len(argv) != 1:
        print("usage: codeql_gate.py <folder with .sarif files>", file=sys.stderr)
        return 2
    files = sorted(Path(argv[0]).glob("**/*.sarif"))
    if not files:
        print(f"error: no .sarif files under {argv[0]}", file=sys.stderr)
        return 2
    findings = [
        f for path in files for f in read_findings(json.loads(path.read_text()))
    ]
    for finding in sorted(findings, key=lambda f: (-(f.score or 0), f.path, f.line)):
        score = "-" if finding.score is None else f"{finding.score:.1f}"
        print(
            f"{finding.band} ({score}) {finding.rule} "
            f"{finding.path}:{finding.line} {finding.message}"
        )
    blocking = [f for f in findings if f.blocks]
    print(
        f"{len(findings)} findings, {len(blocking)} high or critical "
        f"(in {len(files)} file{'s' if len(files) != 1 else ''})"
    )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
