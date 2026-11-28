"""Cohere vector fields in the stock Bedrock model registry."""

import json
from pathlib import Path

import pytest

from pipeline.db.config import _load_embedding_models


@pytest.mark.parametrize(
    ("slot", "model_id", "size"),
    [
        ("aws_cohere_embed_v4_1536", "cohere.embed-v4:0", 1536),
        ("aws_cohere_embed_v4", "cohere.embed-v4:0", 1024),
        ("aws_cohere_embed_v4_512", "cohere.embed-v4:0", 512),
        ("aws_cohere_embed_v4_256", "cohere.embed-v4:0", 256),
        ("aws_cohere_embed_english_v3", "cohere.embed-english-v3", 1024),
        ("aws_cohere_embed_multilingual_v3", "cohere.embed-multilingual-v3", 1024),
    ],
)
def test_stock_cohere_embedding_slot(slot, model_id, size):
    config_path = Path(__file__).resolve().parents[2] / "config.json"
    registry = _load_embedding_models(json.loads(config_path.read_text()))
    model = registry[slot]
    assert model["source"] == "aws_bedrock"
    assert model["model_id"] == model_id
    assert model["size"] == size
    if model_id == "cohere.embed-v4:0":
        assert model["output_dimensionality"] == size
