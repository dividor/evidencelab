"""GET /file/... serves images from the data folder and nothing else."""

import logging
from urllib.parse import quote

import pytest
from fastapi import HTTPException

from ui.backend.routes.documents import serve_file

pytestmark = pytest.mark.unit


@pytest.fixture
def root(monkeypatch, tmp_path):
    """An APP_ROOT with one image in data/ and files around it."""
    monkeypatch.setenv("APP_ROOT", str(tmp_path / "app"))
    monkeypatch.setenv("DATA_MOUNT_PATH", "/mnt/library")
    images = tmp_path / "app" / "data" / "uneg"
    images.mkdir(parents=True)
    (images / "figure.png").write_bytes(b"png")
    (images / "notes.txt").write_text("text")
    for outside in ("app/data-old", "app/config", "elsewhere"):
        folder = tmp_path / outside
        folder.mkdir()
        (folder / "figure.png").write_bytes(b"outside")
    (images / "link.png").symlink_to(tmp_path / "elsewhere" / "figure.png")
    (images / "alias.png").symlink_to(images / "figure.png")
    return tmp_path


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "requested",
    [
        "data/uneg/figure.png",
        "data/./uneg//figure.png",
        "mnt/library/uneg/figure.png",  # stored under DATA_MOUNT_PATH
        "data/uneg/alias.png",  # a link that stays inside data/
        quote(quote("data/uneg/figure.png", safe=""), safe=""),
    ],
)
async def test_serve_file_when_inside_data_then_served(root, requested):
    response = await serve_file(requested)
    assert response.path == str((root / "app/data/uneg/figure.png").resolve())
    assert response.media_type == "image/png"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "requested, status",
    [
        ("data/../config/figure.png", 403),
        ("data/%252e%252e/config/figure.png", 403),
        ("data-old/figure.png", 403),  # starts with the data folder's name
        ("config/figure.png", 403),
        ("data/uneg/link.png", 403),  # a link that leads out of data/
        ("data", 403),
        ("", 403),
        ("data/uneg/figure.png%00.txt", 400),
        ("data/uneg/notes.txt", 403),  # inside data/, but not an image
        ("data/uneg/missing.png", 404),
    ],
)
async def test_serve_file_when_not_an_image_in_data_then_refused(
    root, requested, status
):
    with pytest.raises(HTTPException) as refused:
        await serve_file(requested)
    assert refused.value.status_code == status


@pytest.mark.asyncio
async def test_serve_file_when_absolute_path_outside_data_then_refused(root):
    with pytest.raises(HTTPException) as refused:
        await serve_file(str(root / "elsewhere" / "figure.png"))
    assert refused.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "requested",
    [
        # FastAPI hands the handler the path already decoded once.
        "data/../x\nERROR forged entry",  # refused by the .. check
        "config/x\r\nERROR forged entry",  # outside the data folder
        "data/uneg/x\nERROR forged entry.txt",  # not an image
    ],
)
async def test_serve_file_when_refused_then_path_is_logged_on_one_line(
    root, caplog, requested
):
    with caplog.at_level(logging.WARNING, logger="ui.backend.routes.documents"):
        with pytest.raises(HTTPException):
            await serve_file(requested)
    (message,) = [record.getMessage() for record in caplog.records]
    assert "\n" not in message and "\r" not in message
    assert "\\n" in message
