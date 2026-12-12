"""scripts/ci/codeql_gate.py fails CI on high and critical CodeQL findings."""

import json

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
    assert "2 findings, 1 high or critical (in 1 file)" in out


def test_main_when_only_medium_and_low_then_exit_zero(tmp_path, capsys):
    (tmp_path / "js.sarif").write_text(
        json.dumps(_sarif([_result("js/x")], rules=[_rule("js/x", "6.1")]))
    )
    assert gate.main([str(tmp_path)]) == 0
    assert "1 findings, 0 high or critical" in capsys.readouterr().out


def test_main_when_no_sarif_files_then_error(tmp_path, capsys):
    assert gate.main([str(tmp_path)]) == 2
    assert "no .sarif files" in capsys.readouterr().err
