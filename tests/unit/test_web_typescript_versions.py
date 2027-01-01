"""The web app is type checked by TypeScript 7 and linted through TypeScript 6.

typescript-eslint and the SonarJS plugin call TypeScript 6's programming
interface, which TypeScript 7 doesn't have. So ui/frontend installs both, under
the names Microsoft recommends: "@typescript/native" is TypeScript 7, and
"typescript" is Microsoft's package that passes TypeScript 6 on to other tools.
Each package brings its own command, so `tsc` in the build is TypeScript 7.
"""

import json
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "ui" / "frontend"


@pytest.fixture(name="installed")
def _installed() -> dict:
    return json.loads((FRONTEND / "package-lock.json").read_text())["packages"]


@pytest.mark.unit
def test_build_when_type_checking_then_tsc_is_typescript_7(installed):
    scripts = json.loads((FRONTEND / "package.json").read_text())["scripts"]
    native = installed["node_modules/@typescript/native"]

    assert scripts["build"].startswith("tsc --noEmit && ")
    assert native["name"] == "typescript"
    assert native["version"].split(".")[0] == "7"
    assert "tsc" in native["bin"]


@pytest.mark.unit
def test_lint_when_it_loads_typescript_then_it_gets_typescript_6(installed):
    api = installed["node_modules/typescript"]

    assert api["name"] == "@typescript/typescript6"
    assert api["version"].split(".")[0] == "6"
    # Its own command is tsc6, so it can't take the place of TypeScript 7's tsc.
    assert list(api["bin"]) == ["tsc6"]
    assert installed["node_modules/@typescript/old"]["version"].split(".")[0] == "6"
