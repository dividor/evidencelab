"""Image tags, release notes and release titles for Evidence Lab's releases.

The Publish images workflow (.github/workflows/publish-images.yml) calls this
script, so the rules for what gets published under which name live in one
tested place:

- A merge to ``main`` (or a push to a ``release-X.Y`` patch branch) builds the
  image once. It is published as ``sha-<7 characters of the commit>``, which
  never moves, and as the branch name, which moves to the newest commit. Both
  names are given only after the commit's own CI run on that branch passed, so
  a deployment that follows ``main`` never picks up a commit that failed a
  test or a security scan.
- A release tag on a commit adds names to that commit's image without
  rebuilding it: ``vX.Y.Z-rc.N`` adds ``X.Y.Z-rc.N``; ``vX.Y.Z`` adds
  ``X.Y.Z``, plus ``X.Y`` and ``latest`` when it is the newest release of its
  line and overall.
- Both kinds of tag need the release's ``CHANGELOG.md`` entry at the tagged
  commit, because the release is tagged on the candidate's own commit. The
  ``## [Unreleased]`` section at the top must list nothing by then: everything
  merged at the tagged commit is in the release, so its notes must say so.
- The big tests run only for a release, and block it. Pushing a ``vX.Y.Z-rc.N``
  tag (or pushing to a ``release-X.Y`` branch) runs CI with its release jobs
  (integration tests, the full API image scan, the SBOM) and Demo E2E on that
  commit. A candidate's name is added only once those runs pass, and a
  ``vX.Y.Z`` tag only names a commit whose candidate (or release branch) runs
  passed. Pull requests and merges to ``main`` run only the quick checks.
- A ``vX.Y.Z`` tag becomes a GitHub release titled from the tag's message, with
  the version's ``CHANGELOG.md`` entry as its notes.

Usage:
  release_tags.py branch-tags --branch main --sha <commit> --head <branch head>
  release_tags.py source-tag --sha <commit>
  release_tags.py version-tags --tag vX.Y.Z --existing <file of tag names>
  release_tags.py is-release --tag vX.Y.Z
  release_tags.py release-notes --tag vX.Y.Z --changelog CHANGELOG.md
  release_tags.py release-title --tag vX.Y.Z --tag-type tag --subject "<headline>"
  release_tags.py check-tested --sha <full commit> --runs <workflow runs JSON>
                  [--missing-is-pending]
  release_tags.py check-branch-ci --branch main --sha <full commit>
                  --runs <workflow runs JSON>

Each command prints its result, one item per line, and exits non-zero with a
message on anything it cannot accept. ``check-tested`` and ``check-branch-ci``
exit 3 when the runs have not finished yet, so the workflow can wait for them
(scripts/release/wait_for_runs.sh).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

_VERSION_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$")
_PATCH_BRANCH = re.compile(r"^release-\d+\.\d+$")
_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
_FULL_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHORT_SHA = 7
# Changes merged since the last release are listed under this heading, at the
# top of CHANGELOG.md, until a release entry takes them.
UNRELEASED = "## [Unreleased]"


@dataclass(frozen=True)
class Version:
    """A release version: ``X.Y.Z``, or a candidate ``X.Y.Z-rc.N``."""

    major: int
    minor: int
    patch: int
    rc: Optional[int] = None

    @property
    def is_candidate(self) -> bool:
        return self.rc is not None

    @property
    def line(self) -> str:
        return f"{self.major}.{self.minor}"

    @property
    def number(self) -> str:
        """The version without the leading ``v``: ``1.6.7`` or ``1.6.7-rc.1``."""
        base = f"{self.major}.{self.minor}.{self.patch}"
        return base if self.rc is None else f"{base}-rc.{self.rc}"

    def sort_key(self) -> tuple:
        # A release sorts after all of its candidates.
        return (self.major, self.minor, self.patch, self.rc is None, self.rc or 0)


def parse_version_tag(tag: str) -> Version:
    """Parse ``vX.Y.Z`` or ``vX.Y.Z-rc.N``; anything else is refused."""
    match = _VERSION_TAG.match(tag)
    if not match:
        raise ValueError(
            f"{tag!r} is not a release tag: use vX.Y.Z for a release or "
            "vX.Y.Z-rc.N for a release candidate"
        )
    major, minor, patch, rc = match.groups()
    return Version(int(major), int(minor), int(patch), int(rc) if rc else None)


def source_tag(sha: str) -> str:
    """The image name that never moves for a commit: ``sha-<7 characters>``."""
    if not _COMMIT.match(sha):
        raise ValueError(f"{sha!r} is not a git commit hash")
    return f"sha-{sha[:_SHORT_SHA]}"


def branch_image_tags(branch: str, sha: str, head: str) -> List[str]:
    """Names for an image built from a push to ``main`` or a patch branch.

    ``head`` is the branch's newest commit when publishing. The branch name
    moves only while ``sha`` is still the head, so a slower build of an older
    commit never moves it backwards.
    """
    _check_publishing_branch(branch)
    tags = [source_tag(sha)]
    if head == sha:
        tags.insert(0, branch)
    return tags


def _release_versions(tag_names: Iterable[str]) -> List[Version]:
    """The releases (not candidates) among git tag names.

    Accepts plain names (``v1.6.5``) or ``git ls-remote`` lines
    (``<sha>\\trefs/tags/v1.6.5``). Tags that are not release tags are not
    releases, so they are left out.
    """
    versions = []
    for line in tag_names:
        line = line.strip()
        if not line:
            continue
        name = line.split()[-1].removeprefix("refs/tags/")
        if _VERSION_TAG.match(name):
            version = parse_version_tag(name)
            if not version.is_candidate:
                versions.append(version)
    return versions


def version_image_tags(tag: str, existing_tags: Iterable[str]) -> List[str]:
    """Names a release tag adds to its commit's image.

    ``existing_tags`` are the repository's tags, including ``tag`` itself.
    ``X.Y`` moves only to the newest patch of its line, and ``latest`` only to
    the newest release, so tagging a patch for an older line moves neither.
    """
    version = parse_version_tag(tag)
    if version.is_candidate:
        return [version.number]
    releases = _release_versions(existing_tags) + [version]
    newest = max(releases, key=Version.sort_key)
    newest_in_line = max(
        (v for v in releases if v.line == version.line), key=Version.sort_key
    )
    tags = [version.number]
    if version.sort_key() >= newest_in_line.sort_key():
        tags.append(version.line)
    if version.sort_key() >= newest.sort_key():
        tags.append("latest")
    return tags


def _unreleased_changes(lines: list[str]) -> list[str]:
    """The bullets and theme headings under ``## [Unreleased]``. Its opening
    paragraph, which says what the section is for, doesn't count."""
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == UNRELEASED), None
    )
    if start is None:
        return []
    changes = []
    for line in lines[start + 1 :]:
        if line.startswith("## ["):
            break
        if line.lstrip().startswith(("- ", "* ", "### ")):
            changes.append(line)
    return changes


def release_notes(changelog: str, tag: str) -> str:
    """The release's ``CHANGELOG.md`` entry, from its ``## [X.Y.Z]`` heading.

    A candidate ``vX.Y.Z-rc.N`` needs the entry for ``X.Y.Z`` too: the release
    is tagged on the candidate's own commit, so the entry must already be there.
    """
    version = parse_version_tag(tag)
    release = f"{version.major}.{version.minor}.{version.patch}"
    heading = re.compile(rf"^## \[{re.escape(release)}\] - \d{{4}}-\d{{2}}-\d{{2}}\s*$")
    lines = changelog.splitlines()
    if _unreleased_changes(lines):
        raise ValueError(
            "CHANGELOG.md's [Unreleased] section still lists changes. Everything "
            f"merged at this commit is in {release}: move them into its entry "
            "before tagging"
        )
    start = next((i for i, line in enumerate(lines) if heading.match(line)), None)
    if start is None:
        raise ValueError(
            f"CHANGELOG.md has no '## [{release}] - YYYY-MM-DD' entry at this "
            "commit: merge the changelog entry before tagging"
        )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## [")),
        len(lines),
    )
    entry = "\n".join(lines[start:end]).strip()
    if entry == lines[start].strip():
        raise ValueError(f"The CHANGELOG.md entry for {release} is empty")
    return entry + "\n"


def release_title(tag: str, tag_type: str, subject: str) -> str:
    """``Evidence Lab vX.Y.Z — <headline>``, the headline being the tag's message.

    ``tag_type`` is git's object type for the tag: ``tag`` for an annotated tag,
    ``commit`` for a lightweight one, which has no message and is refused.
    """
    version = parse_version_tag(tag)
    if version.is_candidate:
        raise ValueError(
            f"{tag} is a release candidate: candidates get no GitHub release"
        )
    if tag_type != "tag":
        raise ValueError(
            f"{tag} has no message: release with an annotated tag whose message is "
            f'the headline, for example: git tag -a {tag} -m "<headline>"'
        )
    headline = subject.strip()
    if not headline:
        raise ValueError(f"{tag}'s message is empty: it is the release's headline")
    return f"Evidence Lab {tag} — {headline}"


# The workflows a commit must have passed before a version tag names its image,
# and the kinds of run that count. Only a run for a release counts: one started
# by pushing a release candidate tag or a release-X.Y branch, the only runs
# that include the integration tests, the full image scan and Demo E2E. (A pull
# request's run tests a preview merge, and a merge to main runs only the quick
# checks.) Demo E2E may also be started by hand on the tag or branch.
_REQUIRED_RUNS = {
    "CI": ("push",),
    "Demo E2E": ("push", "workflow_dispatch"),
}
_RELEASE_REF = re.compile(r"v\d+\.\d+\.\d+-rc\.\d+|release-\d+\.\d+")


class NotFinished(ValueError):
    """The runs exist (or are about to) but have not all finished."""


def _check_full_commit(sha: str) -> None:
    if not _FULL_COMMIT.fullmatch(sha):
        raise ValueError(f"Expected a full 40-character commit hash, not {sha!r}")


def _check_publishing_branch(branch: str) -> None:
    if branch != "main" and not _PATCH_BRANCH.match(branch):
        raise ValueError(
            f"Images are published from main and release-X.Y patch branches only, "
            f"not {branch!r}"
        )


def _run_problem(name: str, runs: List[dict], short: str) -> Optional[tuple]:
    """Why the newest of a workflow's release runs doesn't count as passed.

    Returns None when it passed, else ``(kind, message)`` where kind is
    ``missing``, ``running`` or ``failed``.
    """
    if not runs:
        return (
            "missing",
            f"{name} has no release run for {short} (push a release candidate tag, "
            "vX.Y.Z-rc.N, on this commit: its runs are the release's tests)",
        )
    newest = max(runs, key=lambda run: run["run_number"])
    if newest.get("status") != "completed":
        return (
            "running",
            f"{name} for {short} hasn't finished ({newest.get('html_url')})",
        )
    if newest.get("conclusion") != "success":
        return (
            "failed",
            f"{name} for {short} ended '{newest.get('conclusion')}' "
            f"({newest.get('html_url')}): fix it, or re-run it if the failure was "
            "outside the code",
        )
    return None


def _release_runs(runs: List[dict], name: str, events: tuple, sha: str) -> List[dict]:
    return [
        run
        for run in runs
        if run.get("name") == name
        and run.get("head_sha") == sha
        and run.get("event") in events
        and _RELEASE_REF.fullmatch(run.get("head_branch") or "")
    ]


def check_tested(
    runs: Iterable[dict], sha: str, missing_is_pending: bool = False
) -> str:
    """Refuse a commit whose newest release CI or Demo E2E run hasn't passed.

    ``runs`` are GitHub's workflow runs for the commit (``workflow_runs`` from
    ``GET /repos/{owner}/{repo}/actions/runs?head_sha=<sha>``). For each
    required workflow the newest release run decides; a re-run counts, because
    GitHub reports a run's latest attempt.

    Raises :class:`NotFinished` when nothing has failed but a run is still
    going, or (with ``missing_is_pending``, for a candidate tag whose runs are
    just starting) has not appeared yet. Raises ValueError for anything else.
    """
    _check_full_commit(sha)
    short = sha[:_SHORT_SHA]
    runs = list(runs)
    problems = [
        problem
        for name, events in _REQUIRED_RUNS.items()
        if (
            problem := _run_problem(name, _release_runs(runs, name, events, sha), short)
        )
    ]
    if not problems:
        return f"CI and Demo E2E passed for {short}"
    pending = {"running", "missing"} if missing_is_pending else {"running"}
    message = (
        "; ".join(text for _kind, text in problems)
        + ". A version tag names only a commit whose release CI and Demo E2E passed"
    )
    if all(kind in pending for kind, _text in problems):
        raise NotFinished(message)
    raise ValueError(message)


def check_branch_ci(runs: Iterable[dict], branch: str, sha: str) -> str:
    """Refuse to publish a branch commit whose CI run hasn't passed.

    Only the run started by pushing this commit to ``branch`` counts: it runs
    the tests and security scans on the commit itself. A pull request's run
    tested a preview of the merge, and the daily scan runs no tests.

    Raises :class:`NotFinished` while that run is going or has not appeared
    yet (GitHub starts it together with the publishing run), and ValueError
    when it failed or was cancelled.
    """
    _check_publishing_branch(branch)
    _check_full_commit(sha)
    short = sha[:_SHORT_SHA]
    pushes = [
        run
        for run in runs
        if run.get("name") == "CI"
        and run.get("event") == "push"
        and run.get("head_branch") == branch
        and run.get("head_sha") == sha
    ]
    if not pushes:
        raise NotFinished(f"CI has not started for {short} on {branch}")
    problem = _run_problem("CI", pushes, short)
    if problem is None:
        return f"CI passed for {short} on {branch}"
    kind, text = problem
    message = (
        f"{text}. An image is published only for a commit whose CI passed. A newer "
        f"push to {branch} cancels an older commit's CI: the newer commit's image "
        "is published instead"
    )
    if kind == "running":
        raise NotFinished(text)
    raise ValueError(message)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    branch = commands.add_parser("branch-tags", help="names for a branch build")
    branch.add_argument("--branch", required=True)
    branch.add_argument("--sha", required=True)
    branch.add_argument("--head", required=True, help="the branch's newest commit")

    source = commands.add_parser(
        "source-tag", help="the fixed name for a commit's image"
    )
    source.add_argument("--sha", required=True)

    version = commands.add_parser("version-tags", help="names a release tag adds")
    version.add_argument("--tag", required=True)
    version.add_argument(
        "--existing",
        required=True,
        type=Path,
        help="file of the repository's tag names, one per line",
    )

    is_release = commands.add_parser(
        "is-release", help="true for vX.Y.Z, false for a candidate"
    )
    is_release.add_argument("--tag", required=True)

    notes = commands.add_parser("release-notes", help="the version's changelog entry")
    notes.add_argument("--tag", required=True)
    notes.add_argument("--changelog", required=True, type=Path)

    title = commands.add_parser("release-title", help="the GitHub release title")
    title.add_argument("--tag", required=True)
    title.add_argument("--tag-type", required=True)
    title.add_argument("--subject", required=True)

    tested = commands.add_parser(
        "check-tested", help="refuse a commit whose CI or Demo E2E hasn't passed"
    )
    tested.add_argument("--sha", required=True, help="the full commit hash")
    tested.add_argument(
        "--runs",
        required=True,
        type=Path,
        help="GitHub's workflow runs for the commit, as JSON",
    )
    tested.add_argument(
        "--missing-is-pending",
        action="store_true",
        help="a release run that has not appeared yet is still to come (exit 3)",
    )

    branch_ci = commands.add_parser(
        "check-branch-ci", help="refuse a branch commit whose CI hasn't passed"
    )
    branch_ci.add_argument("--branch", required=True)
    branch_ci.add_argument("--sha", required=True, help="the full commit hash")
    branch_ci.add_argument(
        "--runs",
        required=True,
        type=Path,
        help="GitHub's workflow runs for the commit, as JSON",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "branch-tags":
            output = "\n".join(branch_image_tags(args.branch, args.sha, args.head))
        elif args.command == "source-tag":
            output = source_tag(args.sha)
        elif args.command == "version-tags":
            existing = args.existing.read_text().splitlines()
            output = "\n".join(version_image_tags(args.tag, existing))
        elif args.command == "is-release":
            output = "false" if parse_version_tag(args.tag).is_candidate else "true"
        elif args.command == "release-notes":
            output = release_notes(args.changelog.read_text(), args.tag).rstrip("\n")
        elif args.command == "check-tested":
            listing = json.loads(args.runs.read_text())
            output = check_tested(
                listing["workflow_runs"], args.sha, args.missing_is_pending
            )
        elif args.command == "check-branch-ci":
            listing = json.loads(args.runs.read_text())
            output = check_branch_ci(listing["workflow_runs"], args.branch, args.sha)
        else:
            output = release_title(args.tag, args.tag_type, args.subject)
    except NotFinished as exc:
        print(f"waiting: {exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
