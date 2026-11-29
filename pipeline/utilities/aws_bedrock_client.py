"""Amazon Bedrock embeddings and reranking.

Credentials and region come from the standard AWS sources: the
``AWS_ACCESS_KEY_ID`` / ``AWS_SECRET_ACCESS_KEY`` / ``AWS_SESSION_TOKEN`` and
``AWS_REGION`` environment variables, an AWS profile, or the ECS task role.
"""

import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any, Iterable, List, Optional

import boto3
import numpy as np
from botocore.config import Config

logger = logging.getLogger(__name__)

# Bedrock throttles bursts; adaptive retries back off and retry them.
_RETRY_CONFIG = Config(retries={"max_attempts": 10, "mode": "adaptive"})

TITAN_EMBED_V2 = "amazon.titan-embed-text-v2"
COHERE_EMBED_V4 = "cohere.embed-v4:0"
COHERE_EMBED_V3 = {"cohere.embed-english-v3", "cohere.embed-multilingual-v3"}
COHERE_RERANK = "cohere.rerank"
AMAZON_RERANK = "amazon.rerank"


def bedrock_region(region: Optional[str] = None) -> Optional[str]:
    """``region``, else ``AWS_REGION``.

    boto3 reads only ``AWS_DEFAULT_REGION`` (or a profile) by itself, so the
    ``AWS_REGION`` setting is passed to it explicitly. With neither, boto3's
    own default applies and fails loudly if there is none.
    """
    return region or os.getenv("AWS_REGION") or None


@lru_cache(maxsize=None)
def _client_for(region: Optional[str]) -> Any:
    # boto3 clients are thread-safe, so one client per region is shared.
    return boto3.client("bedrock-runtime", region_name=region, config=_RETRY_CONFIG)


def bedrock_runtime_client(region: Optional[str] = None) -> Any:
    """A Bedrock runtime client for ``region`` (default: ``AWS_REGION``)."""
    return _client_for(bedrock_region(region))


def _invoke(client: Any, model_id: str, body: dict) -> dict:
    response = client.invoke_model(
        modelId=model_id,
        body=json.dumps(body),
        contentType="application/json",
        accept="application/json",
    )
    return json.loads(response["body"].read())


class BedrockEmbeddingClient:
    """Embed text with Titan or Cohere on Bedrock."""

    def __init__(
        self,
        model_id: str,
        dimensions: Optional[int] = None,
        region: Optional[str] = None,
        max_workers: int = 8,
        client: Any = None,
        input_type: str = "search_document",
    ):
        self.is_cohere = model_id in COHERE_EMBED_V3 or model_id == COHERE_EMBED_V4
        if not self.is_cohere and not model_id.startswith(TITAN_EMBED_V2):
            raise ValueError(f"Unsupported Bedrock embedding model {model_id!r}")
        if input_type not in {"search_document", "search_query"}:
            raise ValueError(f"Unknown retrieval input type {input_type!r}")
        if model_id in COHERE_EMBED_V3 and dimensions not in (None, 1024):
            raise ValueError("Cohere Embed v3 requires 1024 dimensions")
        if model_id == COHERE_EMBED_V4 and dimensions not in (
            None,
            256,
            512,
            1024,
            1536,
        ):
            raise ValueError(
                "Cohere Embed v4 supports 256, 512, 1024 or 1536 dimensions"
            )
        self.input_type = input_type
        self.model_id = model_id
        self.dimensions = dimensions
        self.max_workers = max_workers
        self._client = client or bedrock_runtime_client(region)
        logger.info(
            "BedrockEmbeddingClient: model=%s, dimensions=%s", model_id, dimensions
        )

    def embed(
        self, documents: Iterable[str], batch_size: int = 0, **kwargs: Any
    ) -> Iterable[np.ndarray]:
        """Yield one embedding per text, in order."""
        texts = list(documents)
        if not texts:
            return
        _validate_texts(texts)
        if self.is_cohere:
            limit = min(batch_size or 32, 96)
            if limit < 1:
                raise ValueError("Embedding batch size must be positive")
            for start in range(0, len(texts), limit):
                yield from self._embed_cohere(texts[start : start + limit])
            return
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            for vector in pool.map(self._embed_one, texts):
                yield np.array(vector, dtype=np.float32)

    def _embed_cohere(self, texts: List[str]) -> Iterable[np.ndarray]:
        body: dict[str, Any] = {"texts": texts, "input_type": self.input_type}
        if self.model_id == COHERE_EMBED_V4:
            size = self.dimensions or 1536
            body.update(output_dimension=size, embedding_types=["float"])
            vectors = _invoke(self._client, self.model_id, body)["embeddings"]["float"]
        else:
            size = 1024
            vectors = _invoke(self._client, self.model_id, body)["embeddings"]
        batch = np.asarray(vectors, dtype=np.float32)
        if batch.shape != (len(texts), size) or not np.isfinite(batch).all():
            raise ValueError(
                f"Invalid embedding batch from {self.model_id}: {batch.shape}"
            )
        yield from batch

    def _embed_one(self, text: str) -> List[float]:
        body: dict = {"inputText": text, "normalize": True}
        if self.dimensions:
            body["dimensions"] = self.dimensions
        return _invoke(self._client, self.model_id, body)["embedding"]


def _validate_texts(texts: List[str]) -> None:
    bad = [i for i, t in enumerate(texts) if not isinstance(t, str) or not t.strip()]
    if bad:
        raise ValueError(
            f"BedrockEmbeddingClient received {len(bad)} empty or non-text "
            f"inputs, first at index {bad[0]}."
        )


def rerank_with_aws_bedrock(
    query: str,
    documents: List[str],
    model_id: str,
    region: Optional[str] = None,
    client: Any = None,
) -> List[float]:
    """Relevance scores for ``documents`` against ``query``, in input order.

    Supports Cohere Rerank and Amazon Rerank on Bedrock. Both take the same
    request and give the same reply; Cohere also needs ``api_version``. Rerank
    models are offered in only some regions, so ``region`` may differ from the
    deployment's own.
    """
    body: dict = {"query": query, "documents": documents, "top_n": len(documents)}
    if model_id.startswith(COHERE_RERANK):
        body["api_version"] = 2
    elif not model_id.startswith(AMAZON_RERANK):
        raise ValueError(
            f"Unsupported Bedrock rerank model {model_id!r}: only Cohere Rerank "
            f"({COHERE_RERANK}-v3-5:0) and Amazon Rerank ({AMAZON_RERANK}-v1:0) "
            "are supported."
        )
    if not documents:
        return []
    data = _invoke(client or bedrock_runtime_client(region), model_id, body)
    return parse_cohere_rerank_scores(data, len(documents))


def parse_cohere_rerank_scores(data: dict, doc_count: int) -> List[float]:
    """Scores in input order from a Cohere or Amazon rerank response."""
    scores: List[Optional[float]] = [None] * doc_count
    for result in data.get("results", []):
        index = result.get("index")
        if not isinstance(index, int) or not 0 <= index < doc_count:
            raise ValueError(f"Bedrock rerank returned an invalid index: {index!r}")
        scores[index] = float(result["relevance_score"])
    missing = [i for i, s in enumerate(scores) if s is None]
    if missing:
        raise ValueError(
            f"Bedrock rerank returned no score for {len(missing)} of "
            f"{doc_count} documents."
        )
    return [float(s) for s in scores if s is not None]
