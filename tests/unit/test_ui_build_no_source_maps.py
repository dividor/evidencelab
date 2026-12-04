"""The production web build publishes no source maps, which would show anyone
who opens the site the app's readable source, comments included."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

DOCKERFILE = Path(__file__).resolve().parents[2] / "ui" / "frontend" / "Dockerfile.prod"


def test_prod_build_when_run_then_source_maps_turned_off():
    lines = [line.strip() for line in DOCKERFILE.read_text().splitlines()]
    build = lines.index("RUN npm run build")
    assert "ENV GENERATE_SOURCEMAP=false" in lines[:build]
