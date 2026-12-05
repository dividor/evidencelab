"""Turn the weekly security scan of main into an issue someone has to close.

CI's security jobs scan main again every Monday (and when run by hand). A
failure there means a new advisory against code nobody changed, so no pull
request shows it. Before this script, the only sign was an email to whoever
last edited the schedule. Now:

- a failed scan opens one issue, labelled ``security-scan`` and assigned to
  the repository's owner, or adds the new run to the issue already open;
- a passing scan closes that issue, linking the run that passed.

Dependabot security updates open the fix pull requests for advisories in
Python and npm packages; this issue covers everything else the scan finds
(an operating-system package in an image, a leaked secret, a code finding).

Usage (in the workflow): ``scan_issue.py failed`` or ``scan_issue.py passed``

Environment:
  REPO      owner/name
  OWNER     the account the issue is assigned to
  RUN_URL   the workflow run, linked from the issue
  FAILED_JOBS  failed only: the names of the jobs that failed, comma-separated
  GH_TOKEN  a token that may create, comment on and close issues (read by gh)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Callable, Optional

LABEL = "security-scan"
TITLE = "The weekly security scan of main failed"

Runner = Callable[..., subprocess.CompletedProcess]


def _gh(run: Runner, repo: str, *args: str) -> str:
    """Run one gh command against ``repo``; raise with gh's message on failure."""
    result = run(
        ["gh", *args, "--repo", repo], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1]} failed: {result.stderr.strip()}")
    return result.stdout


def open_issue_number(run: Runner, repo: str) -> Optional[int]:
    """The number of the open scan issue, or None when there is none."""
    out = _gh(
        run,
        repo,
        "issue",
        "list",
        "--label",
        LABEL,
        "--state",
        "open",
        "--json",
        "number",
    )
    numbers = sorted(issue["number"] for issue in json.loads(out))
    return numbers[0] if numbers else None


def failure_body(run_url: str, failed_jobs: str) -> str:
    """The text for a failed run: what failed, where to look, what to do."""
    return (
        f"The scan of main failed in these jobs: {failed_jobs}.\n\n"
        f"The run and its logs: {run_url}\n\n"
        "Fix what the failed step lists in a pull request. This issue closes "
        "itself when the next scan of main passes."
    )


def report_failure(run: Runner, repo: str, owner: str, run_url: str, jobs: str) -> str:
    """Open the scan issue, or add this run to the one already open."""
    body = failure_body(run_url, jobs)
    number = open_issue_number(run, repo)
    if number is not None:
        _gh(run, repo, "issue", "comment", str(number), "--body", body)
        return f"Added the run to issue #{number}."
    _gh(
        run,
        repo,
        "label",
        "create",
        LABEL,
        "--color",
        "B60205",
        "--description",
        "A scheduled security scan of main failed",
        "--force",
    )
    url = _gh(
        run,
        repo,
        "issue",
        "create",
        "--title",
        TITLE,
        "--body",
        body,
        "--label",
        LABEL,
        "--assignee",
        owner,
    )
    return f"Opened {url.strip()}."


def report_pass(run: Runner, repo: str, run_url: str) -> str:
    """Close the open scan issue, if there is one."""
    number = open_issue_number(run, repo)
    if number is None:
        return "No open scan issue to close."
    _gh(
        run,
        repo,
        "issue",
        "close",
        str(number),
        "--comment",
        f"The scan of main passed: {run_url}",
    )
    return f"Closed issue #{number}."


def main(argv: list[str], env: dict[str, str], run: Runner = subprocess.run) -> int:
    """Entry point: ``failed`` or ``passed``."""
    if len(argv) != 2 or argv[1] not in ("failed", "passed"):
        print("usage: scan_issue.py failed|passed", file=sys.stderr)
        return 2
    repo, run_url = env["REPO"], env["RUN_URL"]
    if argv[1] == "failed":
        message = report_failure(
            run, repo, env["OWNER"], run_url, env.get("FAILED_JOBS") or "unknown"
        )
    else:
        message = report_pass(run, repo, run_url)
    print(message)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv, dict(os.environ)))
