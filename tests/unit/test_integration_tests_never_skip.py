"""The integration tests never skip themselves.

They block a release, so a test that can't check anything must fail. Until
January 2027 four to six of them skipped on every run, releases included. Three
searched for the test report before it was loaded. One asked the highlighter at
an address that doesn't exist, and took the error to mean the AI was down.
"""

import ast
from pathlib import Path

import pytest

INTEGRATION = Path(__file__).resolve().parents[1] / "integration"
SKIPS = {"skip", "skipif", "importorskip", "xfail"}


def _skips(source: str) -> list[int]:
    """Line numbers that skip a test, or expect it to fail."""
    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute) and node.attr in SKIPS
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "path", sorted(INTEGRATION.glob("*.py")), ids=lambda path: path.name
)
def test_integration_file_when_read_then_has_no_skip(path):
    assert _skips(path.read_text(encoding="utf-8")) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "line", ['pytest.skip("no data")', "pytest.mark.skipif(True, reason='x')"]
)
def test_check_when_a_file_skips_then_finds_it(line):
    assert _skips(f"import pytest\n{line}\n") == [2]
