"""The indexer downloads its tokenizer at a pinned commit, set in config.json.

Without a revision, Hugging Face serves whatever the model's main branch
holds that day, so two runs could count tokens with different files.
"""

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.processors.indexing.indexer import IndexProcessor

pytestmark = pytest.mark.unit

TOKENIZER = "intfloat/multilingual-e5-large"
REVISION = "test-revision"
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config.json"


def _processor(chunk_config):
    with patch("pipeline.processors.indexing.indexer.get_db"), patch(
        "pipeline.processors.indexing.indexer.PostgresClient"
    ):
        return IndexProcessor(chunk_config=chunk_config)


def test_indexer_when_revision_missing_then_refuses_to_start():
    with pytest.raises(ValueError, match="tokenizer_revision"):
        _processor({"tokenizer": TOKENIZER, "max_tokens": 450})


def test_indexer_when_revision_empty_then_refuses_to_start():
    with pytest.raises(ValueError, match="tokenizer_revision"):
        _processor(
            {"tokenizer": TOKENIZER, "tokenizer_revision": "", "max_tokens": 450}
        )


def test_init_tokenizer_when_revision_set_then_download_is_pinned():
    processor = _processor(
        {"tokenizer": TOKENIZER, "tokenizer_revision": REVISION, "max_tokens": 450}
    )
    with patch("pipeline.processors.indexing.indexer.AutoTokenizer") as auto, patch(
        "pipeline.processors.indexing.indexer.HuggingFaceTokenizer"
    ), patch("pipeline.processors.indexing.indexer.HybridChunker"):
        processor._init_tokenizer_and_chunker()

    auto.from_pretrained.assert_called_once_with(TOKENIZER, revision=REVISION)
    loaded = auto.from_pretrained.return_value
    assert processor._tokenizer is loaded


def test_init_tokenizer_when_chunker_built_then_it_reuses_the_pinned_tokenizer():
    processor = _processor(
        {"tokenizer": TOKENIZER, "tokenizer_revision": REVISION, "max_tokens": 450}
    )
    with patch("pipeline.processors.indexing.indexer.AutoTokenizer") as auto, patch(
        "pipeline.processors.indexing.indexer.HuggingFaceTokenizer"
    ) as hf_tokenizer, patch(
        "pipeline.processors.indexing.indexer.HybridChunker"
    ) as hybrid:
        processor._init_tokenizer_and_chunker()

    hf_tokenizer.assert_called_once_with(
        tokenizer=auto.from_pretrained.return_value, max_tokens=450
    )
    hybrid.assert_called_once_with(
        tokenizer=hf_tokenizer.return_value, merge_peers=True
    )


def test_stock_config_when_chunk_names_a_tokenizer_then_it_pins_a_commit():
    config = json.loads(CONFIG_PATH.read_text())
    chunk_configs = [
        source["pipeline"]["chunk"]
        for source in config["datasources"].values()
        if "chunk" in source.get("pipeline", {})
    ]

    assert chunk_configs
    for chunk in chunk_configs:
        assert re.fullmatch(r"[0-9a-f]{40}", chunk["tokenizer_revision"])
