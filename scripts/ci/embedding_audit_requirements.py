"""Write the embedding server's package list in a form pip-audit can check.

docker/embedding/requirements.txt pins PyTorch's CPU-only build, for example
``torch==2.16.0+cpu``. ``+cpu`` is a local version label: that version exists
only on PyTorch's own index, so pip-audit can't find it on PyPI, and its
``--strict`` option fails the scan. Advisories are published against the
release, 2.16.0, which is the same code. This writes a copy of the list with
local version labels removed, for CI to audit.

Dependabot regenerates the list with pip-compile, which always writes the
``+cpu`` version, so the list itself keeps it.

Usage: embedding_audit_requirements.py <requirements.txt> <output file>
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Sequence

# An exact pin with a local version label, such as "torch==2.16.0+cpu".
_LOCAL_PIN = re.compile(r"^(?P<pin>[A-Za-z0-9][A-Za-z0-9._-]*==[^\s+#;]+)\+[^\s#;]+")


def without_local_versions(text: str) -> str:
    """Return the requirements text with local version labels removed."""
    return "".join(
        _LOCAL_PIN.sub(r"\g<pin>", line) for line in text.splitlines(keepends=True)
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("requirements", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    args.output.write_text(without_local_versions(args.requirements.read_text()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
