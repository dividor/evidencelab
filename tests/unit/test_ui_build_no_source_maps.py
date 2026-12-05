"""The production web build publishes no source maps, which would show anyone
who opens the site the app's readable source, comments included."""

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

FRONTEND = Path(__file__).resolve().parents[2] / "ui" / "frontend"
DOCKERFILE = FRONTEND / "Dockerfile.prod"


def test_prod_build_when_run_then_source_maps_turned_off():
    config = (FRONTEND / "vite.config.ts").read_text()
    assert re.search(r"^\s*sourcemap: false,$", config, re.MULTILINE)


def test_prod_build_when_run_then_build_fails_if_a_source_map_appears():
    # npm runs postbuild after build, and scripts/check-build.js fails the
    # build on a .map file or a sourceMappingURL comment.
    scripts = json.loads((FRONTEND / "package.json").read_text())["scripts"]
    assert scripts["build"] == "tsc --noEmit && vite build"
    assert scripts["postbuild"].endswith("&& node scripts/check-build.js")


def test_prod_image_when_built_then_runs_the_checked_build():
    lines = [line.strip() for line in DOCKERFILE.read_text().splitlines()]
    # The build may be a plain "RUN npm run build" or the last line of a longer
    # RUN (for example one that mounts a build secret first). It must be the
    # npm script, so the checks after it run too.
    assert any(line.endswith("npm run build") for line in lines)
    assert not any("vite build" in line for line in lines)
