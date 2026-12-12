"""Tests for scripts/ci/image_inputs.py: when a pull request scans an image."""

import re
from pathlib import Path

import pytest

import scripts.ci.image_inputs as ii

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "path",
    [
        "Dockerfile",
        "requirements.txt",
        "ui/backend/requirements.txt",
        "mcp_server/resources/heatmap/package-lock.json",
        ".github/workflows/ci.yml",
    ],
)
def test_changes_api_image_when_an_input_changes_then_true(path):
    assert ii.changes_api_image(["docs/index.md", path])


def test_changes_api_image_when_only_code_or_docs_change_then_false():
    paths = ["ui/backend/main.py", "ui/frontend/src/App.tsx", "docs/admin/x.md", ""]
    assert not ii.changes_api_image(paths)


def test_changes_api_image_when_web_dockerfile_changes_then_false():
    # The web image is built and scanned on every pull request anyway.
    assert not ii.changes_api_image(["ui/frontend/Dockerfile.prod"])


def test_api_image_inputs_when_read_then_cover_every_requirements_file_it_installs():
    dockerfile = (ROOT / "Dockerfile").read_text()
    installed = set(re.findall(r"COPY (\S*requirements\S*\.txt)", dockerfile))
    assert installed <= set(ii.API_IMAGE_INPUTS)


def test_main_when_paths_on_stdin_then_prints_true_or_false(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", ["README.md\n", "Dockerfile\n"])
    assert ii.main([]) == 0
    assert capsys.readouterr().out == "true\n"


@pytest.mark.parametrize(
    "path",
    ["docker/qdrant/Dockerfile", "docker/qdrant/x/y.txt", ".github/workflows/ci.yml"],
)
def test_changes_service_image_when_its_folder_or_ci_changes_then_true(path):
    assert ii.changes_service_image("qdrant", ["docs/index.md", path])


@pytest.mark.parametrize(
    "path",
    ["docker/postgres/Dockerfile", "docker/qdrant-old/Dockerfile", "Dockerfile", ""],
)
def test_changes_service_image_when_other_files_change_then_false(path):
    assert not ii.changes_service_image("qdrant", [path, "ui/backend/main.py"])


def test_main_when_service_given_then_answers_for_that_image(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", ["Dockerfile\n", "docker/redis/Dockerfile\n"])
    assert ii.main(["--service", "caddy"]) == 0
    assert capsys.readouterr().out == "false\n"
    monkeypatch.setattr("sys.stdin", ["docker/caddy/Dockerfile\n"])
    assert ii.main(["--service", "caddy"]) == 0
    assert capsys.readouterr().out == "true\n"
