"""scripts/ci/codeql_gate.py fails CI on high and critical CodeQL findings."""

import json
from pathlib import Path

import pytest

import scripts.ci.codeql_gate as gate

pytestmark = pytest.mark.unit


def _sarif(results, rules, extension_rules=()):
    """A SARIF document shaped as CodeQL writes it."""
    return {
        "runs": [
            {
                "tool": {
                    "driver": {"name": "CodeQL", "rules": list(rules)},
                    "extensions": [
                        {
                            "name": "codeql/python-queries",
                            "rules": list(extension_rules),
                        }
                    ],
                },
                "results": list(results),
            }
        ]
    }


def _rule(rule_id, score):
    properties = {} if score is None else {"security-severity": score}
    return {"id": rule_id, "properties": properties}


def _result(rule_id, path="ui/backend/main.py", line=10, text="Something flows here."):
    return {
        "ruleId": rule_id,
        "message": {"text": text},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": path},
                    "region": {"startLine": line},
                }
            }
        ],
    }


def test_read_findings_when_rule_in_extension_then_its_score_is_used():
    sarif = _sarif(
        [_result("py/sql-injection")],
        rules=[],
        extension_rules=[_rule("py/sql-injection", "8.8")],
    )
    (finding,) = gate.read_findings(sarif)
    assert finding == gate.Finding(
        rule="py/sql-injection",
        score=8.8,
        path="ui/backend/main.py",
        line=10,
        message="Something flows here.",
    )
    assert finding.band == "high"
    assert finding.blocks


@pytest.mark.parametrize(
    "score,band,blocks",
    [
        ("9.8", "critical", True),
        ("7.0", "high", True),
        ("6.9", "medium", False),
        ("3.1", "low", False),
        (None, "none", False),
    ],
)
def test_finding_band_when_scored_then_matches_githubs_bands(score, band, blocks):
    sarif = _sarif([_result("r")], rules=[_rule("r", score)])
    (finding,) = gate.read_findings(sarif)
    assert finding.band == band
    assert finding.blocks is blocks


def test_read_findings_when_message_has_several_lines_then_first_line_kept():
    sarif = _sarif(
        [_result("r", text="First line.\nSecond line.")], rules=[_rule("r", "5.0")]
    )
    assert gate.read_findings(sarif)[0].message == "First line."


def test_main_when_a_high_finding_then_exit_one_and_listed(tmp_path, capsys):
    (tmp_path / "python.sarif").write_text(
        json.dumps(
            _sarif(
                [
                    _result("py/path-injection", "ui/backend/routes/files.py", 42),
                    _result("py/low"),
                ],
                rules=[_rule("py/path-injection", "7.5"), _rule("py/low", "2.0")],
            )
        )
    )
    assert gate.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "high (7.5) py/path-injection ui/backend/routes/files.py:42" in out
    assert "low (2.0) py/low" in out
    assert "2 findings, 1 high or critical, 0 accepted (in 1 file)" in out


def test_main_when_only_medium_and_low_then_exit_zero(tmp_path, capsys):
    (tmp_path / "js.sarif").write_text(
        json.dumps(_sarif([_result("js/x")], rules=[_rule("js/x", "6.1")]))
    )
    assert gate.main([str(tmp_path)]) == 0
    assert "1 findings, 0 high or critical, 0 accepted" in capsys.readouterr().out


def test_main_when_no_sarif_files_then_error(tmp_path, capsys):
    assert gate.main([str(tmp_path)]) == 2
    assert "no .sarif files" in capsys.readouterr().err


KEY_RULE = "py/weak-sensitive-data-hashing"
ROOT = Path(__file__).resolve().parents[2]


def _checkout(tmp_path, path, lines):
    """A file in a stand-in checkout, for the gate to read the flagged line."""
    file = tmp_path / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n".join(lines) + "\n")


def _key_scan(tmp_path, results):
    sarif = tmp_path / "results" / "python.sarif"
    sarif.parent.mkdir()
    sarif.write_text(json.dumps(_sarif(results, rules=[_rule(KEY_RULE, "7.5")])))
    return str(sarif.parent)


def _accepted_checkout(tmp_path, extra=()):
    """A stand-in checkout holding each accepted line, after a line of other
    code, plus ``extra`` lines at the end of the first accepted file."""
    files: dict[str, list[str]] = {}
    for entry in gate.ACCEPTED:
        files.setdefault(entry.path, ["import hashlib"]).append("        " + entry.code)
    files[gate.ACCEPTED[0].path].extend(extra)
    for path, lines in files.items():
        _checkout(tmp_path, path, lines)
    return [_result(KEY_RULE, e.path, 2) for e in gate.ACCEPTED]


def test_main_when_finding_is_accepted_then_passes_and_says_why(tmp_path, capsys):
    folder = _key_scan(tmp_path, _accepted_checkout(tmp_path))
    assert gate.main([folder], root=tmp_path) == 0
    out = capsys.readouterr().out
    assert f"accepted: {gate.ACCEPTED[0].reason}" in out
    assert "3 findings, 0 high or critical, 3 accepted" in out


def test_main_when_same_file_has_another_finding_then_it_fails(tmp_path, capsys):
    other = "digest = hashlib.sha256(other.encode()).hexdigest()"
    results = _accepted_checkout(tmp_path, extra=[other])
    results.append(_result(KEY_RULE, gate.ACCEPTED[0].path, 3))
    folder = _key_scan(tmp_path, results)
    assert gate.main([folder], root=tmp_path) == 1
    assert "1 high or critical, 3 accepted" in capsys.readouterr().out


def test_main_when_accepted_line_is_in_another_file_then_it_fails(tmp_path, capsys):
    results = _accepted_checkout(tmp_path)
    _checkout(tmp_path, "ui/backend/routes/users.py", [gate.ACCEPTED[0].code])
    results.append(_result(KEY_RULE, "ui/backend/routes/users.py", 1))
    folder = _key_scan(tmp_path, results)
    assert gate.main([folder], root=tmp_path) == 1
    assert "1 high or critical, 3 accepted" in capsys.readouterr().out


def test_main_when_another_rule_flags_the_accepted_line_then_it_fails(tmp_path, capsys):
    results = _accepted_checkout(tmp_path)
    results.append(_result("py/other", gate.ACCEPTED[0].path, 2))
    sarif = tmp_path / "results" / "python.sarif"
    sarif.parent.mkdir()
    sarif.write_text(
        json.dumps(
            _sarif(results, rules=[_rule(KEY_RULE, "7.5"), _rule("py/other", "8.1")])
        )
    )
    assert gate.main([str(sarif.parent)], root=tmp_path) == 1
    assert "1 high or critical, 3 accepted" in capsys.readouterr().out


def test_main_when_accepted_line_is_gone_then_it_fails(tmp_path, capsys):
    # The rule ran and found nothing: the exception has outlived its code.
    folder = _key_scan(tmp_path, [])
    assert gate.main([folder], root=tmp_path) == 1
    out = capsys.readouterr().out
    assert "no longer matches a finding: remove it from ACCEPTED" in out
    assert "0 high or critical, 0 accepted" in out


def test_main_when_rule_did_not_run_then_its_exceptions_are_not_checked(
    tmp_path, capsys
):
    # The JavaScript job: the Python rule isn't in its results file at all.
    sarif = tmp_path / "js.sarif"
    sarif.write_text(json.dumps(_sarif([], rules=[_rule("js/x", "6.1")])))
    assert gate.main([str(tmp_path)], root=tmp_path) == 0
    assert "no longer matches" not in capsys.readouterr().out


def test_main_when_accepted_rule_scores_below_high_then_listed_without_reason(
    tmp_path, capsys
):
    entry = gate.ACCEPTED[0]
    _checkout(tmp_path, entry.path, [entry.code])
    sarif = tmp_path / "python.sarif"
    sarif.write_text(
        json.dumps(
            _sarif(
                [_result("py/medium", entry.path, 1)], rules=[_rule("py/medium", "5.0")]
            )
        )
    )
    assert gate.main([str(tmp_path)], root=tmp_path) == 0
    assert "accepted:" not in capsys.readouterr().out


@pytest.mark.parametrize("entry", gate.ACCEPTED, ids=lambda e: e.path)
def test_accepted_when_read_then_its_line_is_in_the_code_once(entry):
    lines = [line.strip() for line in (ROOT / entry.path).read_text().splitlines()]
    assert lines.count(entry.code) == 1
