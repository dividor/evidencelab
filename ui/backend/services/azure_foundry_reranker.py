"""Azure Foundry reranker via Cohere API."""

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pipeline.utilities.llm_retry import delay_for_attempt, retry_after_from_headers

logger = logging.getLogger(__name__)

# Azure Foundry's Cohere reranker allows few requests a minute (20 at capacity
# 20, measured 2026-12-02). Several searches at once, such as a Brief section's
# research streams, use that up, and Azure answers HTTP 429 with
# ``retry-after-ms`` (about 1.3 s). Waiting as asked gets the call through: with
# the window used up, four callers got through after 2 to 4 tries, within 3 to
# 9 seconds. This is the longest a call waits in total before it fails.
MAX_WAIT_SETTING = "AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS"
DEFAULT_MAX_WAIT_SECONDS = 30.0
_FIRST_BACKOFF_SECONDS = 1.0


def _get_azure_foundry_rerank_endpoint(config: Dict[str, Any], deployment: str) -> str:
    endpoint = (
        config.get("endpoint_url")
        or config.get("endpoint")
        or os.getenv("AZURE_FOUNDRY_ENDPOINT")
    )
    if not endpoint:
        raise ValueError("Azure Foundry rerank endpoint not configured.")
    azure_base = endpoint.rstrip("/")
    if "/providers/cohere/" in azure_base:
        return azure_base
    if "/openai/deployments/" in azure_base:
        azure_base = azure_base.split("/openai/deployments/")[0]
    if azure_base.endswith(".openai.azure.com"):
        azure_base = azure_base.replace(".openai.azure.com", ".services.ai.azure.com")
    return f"{azure_base}/providers/cohere/v2/rerank"


def _get_azure_foundry_api_key() -> str:
    api_key = os.getenv("AZURE_FOUNDRY_KEY")
    if not api_key:
        raise ValueError("AZURE_FOUNDRY_KEY is required for Azure Foundry reranking.")
    return api_key


def _scores_from_results(results: Any, doc_count: int) -> Optional[List[float]]:
    if not results:
        return None
    has_index = all(isinstance(r, dict) and "index" in r for r in results)
    if has_index:
        scores: List[Optional[float]] = [None] * doc_count
        for result in results:
            idx = result["index"]
            score = (
                result.get("relevance_score")
                or result.get("score")
                or result.get("relevanceScore")
            )
            if score is None or not isinstance(idx, int) or idx < 0 or idx >= doc_count:
                return None
            scores[idx] = score
        if any(s is None for s in scores):
            return None
        return [float(s) for s in scores]  # type: ignore[arg-type]
    scores_list = []
    for result in results:
        score = result.get("score")
        if score is None:
            score = result.get("relevance_score")
        if score is None:
            score = result.get("relevanceScore")
        if score is None:
            return None
        scores_list.append(score)
    if len(scores_list) != doc_count:
        return None
    return scores_list


def _scores_from_list(scores: Any) -> Optional[List[float]]:
    if not isinstance(scores, list):
        return None
    if not all(isinstance(score, (float, int)) for score in scores):
        return None
    return [float(score) for score in scores]


def _scores_from_data(data: Any, doc_count: int) -> Optional[List[float]]:
    if not isinstance(data, dict):
        return None
    scores = data.get("scores") or data.get("results") or data.get("data")
    if scores is None:
        return None
    if isinstance(scores, list) and all(isinstance(item, dict) for item in scores):
        return _scores_from_results(scores, doc_count)
    if isinstance(scores, list):
        parsed_scores = _scores_from_list(scores)
        if parsed_scores and len(parsed_scores) == doc_count:
            return parsed_scores
    return None


def parse_azure_rerank_response(response_text: Any, doc_count: int) -> List[float]:
    if isinstance(response_text, str):
        try:
            data = json.loads(response_text)
        except json.JSONDecodeError:
            raise ValueError("Azure rerank response is not valid JSON.")
    else:
        data = response_text

    scores = _scores_from_data(data, doc_count)
    if scores is None:
        raise ValueError("Azure rerank response missing scores.")
    return scores


def rerank_with_azure_foundry(
    query: str,
    documents: List[str],
    deployment: str,
    config: Dict[str, Any],
) -> List[float]:
    payload = {
        "model": deployment,
        "query": query,
        "documents": documents,
        "top_n": len(documents),
    }
    endpoint = _get_azure_foundry_rerank_endpoint(config, deployment)
    if not endpoint.startswith("https://"):
        raise ValueError(f"Azure Foundry endpoint must use HTTPS, got: {endpoint!r}")
    api_key = _get_azure_foundry_api_key()
    request = Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"api-key": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    response_text = _post_waiting_out_rate_limits(request, deployment)
    return parse_azure_rerank_response(response_text, len(documents))


def max_wait_seconds() -> float:
    """The total wait allowed for a rate-limited call; ``0`` turns waiting off."""
    raw = os.getenv(MAX_WAIT_SETTING)
    if raw is None or not raw.strip():
        return DEFAULT_MAX_WAIT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{MAX_WAIT_SETTING} must be a number of seconds, got {raw!r}")
    if value < 0:
        raise ValueError(f"{MAX_WAIT_SETTING} must not be negative, got {raw!r}")
    return value


def _post_waiting_out_rate_limits(request: Request, deployment: str) -> str:
    """POST REQUEST; on HTTP 429 wait as Azure asks and send it again.

    Only a rate limit is waited out. Any other error, and a 429 once the total
    wait would pass ``max_wait_seconds()``, is raised as before.
    """
    budget = max_wait_seconds()
    waited = 0.0
    attempt = 0
    while True:
        try:
            with urlopen(request, timeout=10) as response:
                return response.read().decode("utf-8")
        except HTTPError as exc:
            if exc.code != 429:
                raise
            attempt += 1
            delay = delay_for_attempt(
                attempt,
                base=_FIRST_BACKOFF_SECONDS,
                cap=max(budget, _FIRST_BACKOFF_SECONDS),
                retry_after=retry_after_from_headers(exc.headers),
            )
            if waited + delay > budget:
                logger.error(
                    "Azure Foundry reranker %s still rate-limited (HTTP 429) after "
                    "waiting %.1fs of the %.0fs allowed by %s; giving up",
                    deployment,
                    waited,
                    budget,
                    MAX_WAIT_SETTING,
                )
                raise
            logger.warning(
                "Azure Foundry reranker %s is rate-limited (HTTP 429); trying again "
                "in %.1fs (waited %.1fs of %.0fs)",
                deployment,
                delay,
                waited,
                budget,
            )
            time.sleep(delay)
            waited += delay
