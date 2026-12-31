"""Dependabot's updates can pass CI.

Until December 2026 two kinds of Dependabot pull request failed CI every time
and were never merged:

- A package pinned in both requirements.txt and ui/backend/requirements.txt
  was updated in one file only, so pip could not install the two files
  together (#844, #848).
- CodeQL's init and analyze actions were updated in separate pull requests,
  so each ran two different CodeQL releases (#865, #867).
"""

import re
from fnmatch import fnmatch
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
CONFIG = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())


def _entries(ecosystem: str) -> list[dict]:
    return [u for u in CONFIG["updates"] if u["package-ecosystem"] == ecosystem]


def _directories(entry: dict) -> list[str]:
    return entry.get("directories", [entry.get("directory")])


def test_dependabot_when_read_then_root_and_api_requirements_update_together():
    entries = [
        e for e in _entries("pip") if {"/", "/ui/backend"} & set(_directories(e))
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert {"/", "/ui/backend"} <= set(_directories(entry))
    groups = entry.get("groups", {})
    assert any(g.get("group-by") == "dependency-name" for g in groups.values())


def test_dependabot_when_read_then_codeql_actions_update_together():
    (entry,) = _entries("github-actions")
    groups = entry.get("groups", {}).values()
    for action in ("github/codeql-action/init", "github/codeql-action/analyze"):
        matching = [
            g for g in groups if any(fnmatch(action, p) for p in g.get("patterns", []))
        ]
        assert matching, action
    init_group = next(
        g
        for g in groups
        if any(fnmatch("github/codeql-action/init", p) for p in g.get("patterns", []))
    )
    assert any(
        fnmatch("github/codeql-action/analyze", p) for p in init_group["patterns"]
    )


def test_workflows_when_read_then_every_codeql_action_uses_one_release():
    pins = set()
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        pins |= set(
            re.findall(
                r"github/codeql-action/\w[\w-]*@([0-9a-f]{40})", workflow.read_text()
            )
        )
    assert len(pins) == 1, pins
