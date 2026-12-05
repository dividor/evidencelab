"""The chunker uses the minimum passage size set in config.json.

The indexer read `min_substantive_size` from the data source's chunk settings
but never passed it to the chunker, so the chunker's built-in 100 characters
always applied. The stock config.json sets 50.
"""

from unittest.mock import patch

import pytest

from pipeline.processors.indexing.indexer import IndexProcessor

pytestmark = pytest.mark.unit

TOKENIZER = "intfloat/multilingual-e5-large"
REVISION = "test-revision"


def _chunker_for(chunk_config):
    with patch("pipeline.processors.indexing.indexer.get_db"), patch(
        "pipeline.processors.indexing.indexer.PostgresClient"
    ):
        processor = IndexProcessor(chunk_config=chunk_config)
    with patch("pipeline.processors.indexing.indexer.AutoTokenizer"), patch(
        "pipeline.processors.indexing.indexer.HuggingFaceTokenizer"
    ), patch("pipeline.processors.indexing.indexer.HybridChunker"):
        processor._init_tokenizer_and_chunker()
    return processor._chunker_instance


def test_init_chunker_when_config_sets_min_substantive_size_then_chunker_uses_it():
    chunker = _chunker_for(
        {
            "tokenizer": TOKENIZER,
            "tokenizer_revision": REVISION,
            "max_tokens": 450,
            "min_substantive_size": 50,
        }
    )

    assert chunker.min_substantive_size == 50


def test_init_chunker_when_config_omits_min_substantive_size_then_100_applies():
    chunker = _chunker_for(
        {"tokenizer": TOKENIZER, "tokenizer_revision": REVISION, "max_tokens": 450}
    )

    assert chunker.min_substantive_size == 100
