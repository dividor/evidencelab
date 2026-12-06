"""_is_qdrant_cloud recognises Qdrant Cloud by the URL's host, not its text."""

import pytest

from pipeline.db.database import _is_qdrant_cloud

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "url",
    [
        "https://abc-123.eu-central-1-0.aws.cloud.qdrant.io:6333",
        "https://cloud.qdrant.io",
    ],
)
def test_is_qdrant_cloud_when_host_is_under_cloud_qdrant_io_then_true(url):
    assert _is_qdrant_cloud(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:6333",
        "http://qdrant:6333",
        "https://cloud.qdrant.io.example.com",
        "https://example.com/cloud.qdrant.io",
        "https://notcloud.qdrant.io",
    ],
)
def test_is_qdrant_cloud_when_host_is_elsewhere_then_false(url):
    assert not _is_qdrant_cloud(url)
