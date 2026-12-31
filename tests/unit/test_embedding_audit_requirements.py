"""CI audits the embedding server's packages, PyTorch's CPU-only build included.

pip-compile, and Dependabot with it, pins torch as ``torch==X+cpu``. pip-audit
can't find that version on PyPI and its --strict option fails the scan, so CI
audits a copy of the list with the local version label removed.
"""

import re
from pathlib import Path

import pytest

from scripts.ci.embedding_audit_requirements import main, without_local_versions

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
EMBEDDING_REQUIREMENTS = ROOT / "docker" / "embedding" / "requirements.txt"


def test_without_local_versions_when_cpu_build_pinned_then_plain_release():
    assert without_local_versions("torch==2.16.0+cpu\n") == "torch==2.16.0\n"


def test_without_local_versions_when_other_lines_then_unchanged():
    text = (
        "# A comment with +cpu in it\n"
        "--extra-index-url https://download.pytorch.org/whl/cpu\n"
        "\n"
        "fastapi==0.166.0\n"
        "torch==2.16.0+cu128 ; platform_system == 'Linux'\n"
        "# The following packages are considered to be unsafe in a requirements file:\n"
        "setuptools==84.2.1"
    )
    expected = text.replace("torch==2.16.0+cu128", "torch==2.16.0")
    assert without_local_versions(text) == expected


def test_main_when_run_then_writes_copy_without_local_versions(tmp_path):
    source = tmp_path / "requirements.txt"
    source.write_text("numpy==2.5.5\ntorch==2.16.0+cpu\n")
    output = tmp_path / "audit.txt"
    assert main([str(source), str(output)]) == 0
    assert output.read_text() == "numpy==2.5.5\ntorch==2.16.0\n"
    assert source.read_text() == "numpy==2.5.5\ntorch==2.16.0+cpu\n"


def test_embedding_requirements_when_converted_then_every_package_is_a_plain_pin():
    pins = [
        line
        for line in without_local_versions(
            EMBEDDING_REQUIREMENTS.read_text()
        ).splitlines()
        if line and not line.startswith(("#", "--"))
    ]
    assert pins
    for line in pins:
        assert re.fullmatch(r"[a-z0-9][a-z0-9._-]*==[0-9][0-9A-Za-z.]*", line), line
    assert any(line.startswith("torch==") for line in pins)
