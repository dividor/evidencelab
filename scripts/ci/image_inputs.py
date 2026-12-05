"""Say whether a pull request changes what goes into the API image.

CI's container-scan job builds and scans the web image on every pull request
(it is quick, and it is the only pull-request build of the production web
image). Building and scanning the API image takes about 13 minutes, so on a
pull request it runs only when the pull request changes one of the files that
decide what the image contains: the Dockerfile, the requirements files, the
Heatmapper app's packages, or CI's own settings. Every release (a candidate
tag or a release-X.Y push) and the weekly scan of main scan it in full.

Usage: the pull request's changed file paths on standard input, one per line.
Prints ``true`` or ``false``.
"""

from __future__ import annotations

import fnmatch
import sys
from typing import Iterable

API_IMAGE_INPUTS = (
    "Dockerfile",
    ".dockerignore",
    "requirements.txt",
    "ui/backend/requirements.txt",
    "mcp_server/resources/heatmap/package.json",
    "mcp_server/resources/heatmap/package-lock.json",
    ".github/workflows/ci.yml",
)


def changes_api_image(paths: Iterable[str]) -> bool:
    """True when any changed path is one of the API image's inputs."""
    return any(
        fnmatch.fnmatchcase(path.strip(), pattern)
        for path in paths
        if path.strip()
        for pattern in API_IMAGE_INPUTS
    )


def main() -> int:
    print("true" if changes_api_image(sys.stdin) else "false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
