"""The one-off script that gives named owners' briefs their voices.

Its database work runs against the real database in
tests/integration/test_brief_library_db.py; this covers its command line.
"""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "fixes" / "bring_brief_voices.py"
)
_spec = importlib.util.spec_from_file_location("bring_brief_voices", _SCRIPT_PATH)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

pytestmark = pytest.mark.unit


def test_parse_args_when_owners_named_then_dry_run_by_default():
    args = script.parse_args(["--owner", "a@example.org", "--owner", "b@example.org"])
    assert args.owner == ["a@example.org", "b@example.org"]
    assert args.apply is False


def test_parse_args_when_apply_given_then_writes():
    assert script.parse_args(["--owner", "a@example.org", "--apply"]).apply is True


def test_parse_args_when_no_owner_then_refused():
    with pytest.raises(SystemExit):
        script.parse_args([])
