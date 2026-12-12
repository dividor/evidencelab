"""Say whether a pull request changes what goes into an image CI scans.

CI's container-scan job builds and scans the web image on every pull request
(it is quick, and it is the only pull-request build of the production web
image). Building and scanning the API image takes about 13 minutes, so on a
pull request it runs only when the pull request changes one of the files that
decide what the image contains: the Dockerfile, the requirements files, the
Heatmapper app's packages, or CI's own settings. Every release (a candidate
tag or a release-X.Y push) and the daily scan of main scan it in full.

The images of the services Evidence Lab runs beside its own code (Caddy,
Postgres, Qdrant, the embedding server, Redis, Mailpit) are each built from
docker/<name>/. CI's service-images job builds and scans one of them on a pull
request only when the pull request changes that folder or CI's settings, and
every one of them on a release and on the daily scan of main.

Usage: the pull request's changed file paths on standard input, one per line.
Prints ``true`` or ``false``: for the API image, or with ``--service <name>``
for the service image built from docker/<name>/.
"""

from __future__ import annotations

import argparse
import fnmatch
import sys
from typing import Iterable, Sequence

API_IMAGE_INPUTS = (
    "Dockerfile",
    ".dockerignore",
    "requirements.txt",
    "ui/backend/requirements.txt",
    "mcp_server/resources/heatmap/package.json",
    "mcp_server/resources/heatmap/package-lock.json",
    ".github/workflows/ci.yml",
)

CI_SETTINGS = ".github/workflows/ci.yml"


def changes_api_image(paths: Iterable[str]) -> bool:
    """True when any changed path is one of the API image's inputs."""
    return any(
        fnmatch.fnmatchcase(path.strip(), pattern)
        for path in paths
        if path.strip()
        for pattern in API_IMAGE_INPUTS
    )


def changes_service_image(name: str, paths: Iterable[str]) -> bool:
    """True when any changed path is in docker/<name>/ or is CI's settings."""
    folder = f"docker/{name}/"
    return any(
        path.strip().startswith(folder) or path.strip() == CI_SETTINGS for path in paths
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--service", help="a folder in docker/, such as qdrant")
    args = parser.parse_args(argv)
    if args.service:
        changed = changes_service_image(args.service, sys.stdin)
    else:
        changed = changes_api_image(sys.stdin)
    print("true" if changed else "false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
