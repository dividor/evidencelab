"""Tests for scripts/ci/scan_issue.py: a failed weekly scan becomes an issue."""

import json
import subprocess

import pytest

import scripts.ci.scan_issue as si

pytestmark = pytest.mark.unit

RUN_URL = "https://github.com/o/r/actions/runs/9"
ENV = {"REPO": "o/r", "OWNER": "someone", "RUN_URL": RUN_URL}


class FakeGh:
    """Stands in for subprocess.run of the gh CLI; records each call."""

    def __init__(self, open_issues=(), fail_on=None):
        self.open_issues = list(open_issues)
        self.fail_on = fail_on
        self.calls = []

    def __call__(self, args, capture_output=True, text=True, check=False):
        self.calls.append(args)
        verb = " ".join(args[1:3])
        if verb == self.fail_on:
            return subprocess.CompletedProcess(args, 1, "", "HTTP 403")
        if verb == "issue list":
            out = json.dumps([{"number": n} for n in self.open_issues])
        elif verb == "issue create":
            out = "https://github.com/o/r/issues/41\n"
        else:
            out = ""
        return subprocess.CompletedProcess(args, 0, out, "")

    def verbs(self):
        return [" ".join(call[1:3]) for call in self.calls]


def test_main_when_scan_failed_and_no_issue_open_then_opens_assigned_issue(capsys):
    gh = FakeGh()

    code = si.main(
        ["scan_issue.py", "failed"],
        {**ENV, "FAILED_JOBS": "container-scan"},
        run=gh,
    )

    assert code == 0
    assert gh.verbs() == ["issue list", "label create", "issue create"]
    create = gh.calls[-1]
    assert create[create.index("--assignee") + 1] == "someone"
    assert create[create.index("--label") + 1] == si.LABEL
    body = create[create.index("--body") + 1]
    assert "container-scan" in body and RUN_URL in body
    assert all(call[-2:] == ["--repo", "o/r"] for call in gh.calls)
    assert "Opened https://github.com/o/r/issues/41." in capsys.readouterr().out


def test_main_when_scan_failed_and_issue_open_then_comments_instead_of_duplicating():
    gh = FakeGh(open_issues=[12])

    si.main(["scan_issue.py", "failed"], {**ENV, "FAILED_JOBS": "sbom"}, run=gh)

    assert gh.verbs() == ["issue list", "issue comment"]
    assert gh.calls[-1][3] == "12"


def test_main_when_scan_passed_and_issue_open_then_closes_it_with_the_run():
    gh = FakeGh(open_issues=[12])

    si.main(["scan_issue.py", "passed"], ENV, run=gh)

    assert gh.verbs() == ["issue list", "issue close"]
    close = gh.calls[-1]
    assert close[3] == "12"
    assert RUN_URL in close[close.index("--comment") + 1]


def test_main_when_scan_passed_and_nothing_open_then_changes_nothing():
    gh = FakeGh()

    si.main(["scan_issue.py", "passed"], ENV, run=gh)

    assert gh.verbs() == ["issue list"]


def test_main_when_gh_refuses_then_raises_with_its_message():
    gh = FakeGh(fail_on="issue create")

    with pytest.raises(RuntimeError, match="HTTP 403"):
        si.main(["scan_issue.py", "failed"], ENV, run=gh)


def test_main_when_argument_unknown_then_returns_usage_error():
    assert si.main(["scan_issue.py", "maybe"], ENV, run=FakeGh()) == 2
