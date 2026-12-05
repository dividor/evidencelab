import argparse
import json
import random
import statistics
import threading
import time
import urllib.parse
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import requests

DEFAULT_QUERY_WORDS = [
    "evaluation",
    "food",
    "security",
    "health",
    "education",
    "nutrition",
    "humanitarian",
    "crisis",
    "refugee",
    "displacement",
    "conflict",
    "drought",
    "resilience",
    "gender",
    "protection",
    "shelter",
    "water",
    "sanitation",
    "hygiene",
    "livelihood",
    "agriculture",
    "climate",
    "adaptation",
    "emergency",
    "response",
    "recovery",
    "preparedness",
    "coordination",
    "accountability",
    "monitoring",
    "assessment",
    "survey",
    "baseline",
    "indicator",
    "outcome",
    "impact",
    "sustainability",
    "capacity",
    "partnership",
    "community",
    "vulnerability",
    "poverty",
    "malnutrition",
    "stunting",
    "wasting",
    "mortality",
    "morbidity",
    "access",
    "coverage",
    "quality",
    "effectiveness",
    "efficiency",
    "relevance",
    "coherence",
    "inclusion",
    "equity",
    "rights",
    "governance",
    "policy",
    "strategy",
    "programme",
    "intervention",
    "targeting",
    "distribution",
    "supply",
    "logistics",
    "procurement",
    "budget",
    "funding",
    "donor",
    "beneficiary",
    "household",
    "child",
    "women",
    "youth",
    "urban",
    "rural",
    "market",
    "price",
    "inflation",
    "trade",
    "cereal",
    "grain",
    "rice",
    "maize",
    "wheat",
    "livestock",
    "fisheries",
    "forest",
    "land",
    "soil",
    "irrigation",
    "rainfall",
    "flood",
    "earthquake",
    "cyclone",
    "pandemic",
    "disease",
    "vaccination",
    "migration",
    "returnee",
    "host",
    "camp",
    "settlement",
    "integration",
]

DEFAULT_SECTION_TYPES = [
    "executive_summary",
    "context",
    "methodology",
    "findings",
    "conclusions",
    "recommendations",
    "other",
]


def parse_bool(value: str) -> bool:
    value_lower = value.strip().lower()
    if value_lower in {"true", "1", "yes", "y"}:
        return True
    if value_lower in {"false", "0", "no", "n"}:
        return False
    raise ValueError(f"Invalid boolean value: {value}")


def build_search_url(
    base_url: str,
    search_path: str,
    query: str,
    data_source: str,
    rerank: bool,
    dense_weight: float,
    recency_boost: bool,
    recency_weight: float,
    recency_scale_days: int,
    section_types: list[str],
    keyword_boost_short_queries: bool,
    min_chunk_size: int,
    limit: int,
    model: str | None,
    rerank_model: str | None,
    rerank_model_page_size: int,
    document_type: str | None,
    published_year: str | None,
) -> str:
    params = {
        "q": query,
        "limit": str(limit),
        "data_source": data_source,
        "dense_weight": str(dense_weight),
        "rerank": str(rerank).lower(),
        "recency_boost": str(recency_boost).lower(),
        "recency_weight": str(recency_weight),
        "recency_scale_days": str(recency_scale_days),
        "section_types": ",".join(section_types),
        "keyword_boost_short_queries": str(keyword_boost_short_queries).lower(),
    }
    if min_chunk_size > 0:
        params["min_chunk_size"] = str(min_chunk_size)
    if rerank_model_page_size > 0:
        params["rerank_model_page_size"] = str(rerank_model_page_size)
    if model:
        params["model"] = model
    if rerank_model:
        params["rerank_model"] = rerank_model
    if document_type:
        params["document_type"] = document_type
    if published_year:
        params["published_year"] = published_year

    query_string = urllib.parse.urlencode(params)
    return f"{base_url.rstrip('/')}/{search_path.strip('/')}?{query_string}"


def generate_unique_queries(
    all_words: list[str], count: int, min_words: int = 2, max_words: int = 5
) -> list[str]:
    seen: set[str] = set()
    queries: list[str] = []
    max_attempts = count * 10
    attempts = 0
    while len(queries) < count and attempts < max_attempts:
        n = random.randint(min_words, min(max_words, len(all_words)))
        q = " ".join(random.sample(all_words, n))
        if q not in seen:
            seen.add(q)
            queries.append(q)
        attempts += 1
    return queries


def _count_results(body: str) -> int:
    """How many results a search answer holds, or -1 if it can't tell."""
    try:
        data = json.loads(body)
        if isinstance(data, dict) and "total" in data:
            return data["total"]
        if isinstance(data, dict) and "results" in data:
            return len(data["results"])
        if isinstance(data, list):
            return len(data)
    except (json.JSONDecodeError, TypeError, ValueError):
        return -1
    return -1


def execute_request(
    url: str, timeout: float, api_key: str | None = None
) -> tuple[int, float, str | None, int]:
    start_time = time.perf_counter()
    # Ask for an uncompressed answer, as the earlier urllib client did, so
    # timings stay comparable. requests still unpacks a gzip answer itself.
    headers = {"Accept-Encoding": "identity"}
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        response.raise_for_status()
        if not 200 <= response.status_code < 300:
            raise requests.HTTPError(
                f"Unexpected HTTP {response.status_code}", response=response
            )
        body = response.content.decode("utf-8", errors="replace")
        duration = time.perf_counter() - start_time
        return response.status_code, duration, None, _count_results(body)
    except Exception as exc:
        duration = time.perf_counter() - start_time
        return 0, duration, str(exc), 0


def load_model_combo(combo_name: str) -> dict:
    config_path = Path(__file__).resolve().parent.parent.parent / "config.json"
    if not config_path.exists():
        raise FileNotFoundError(f"config.json not found at {config_path}")
    with open(config_path, encoding="utf-8") as fh:
        config = json.load(fh)
    combos = config.get("ui_model_combos", {})
    if combo_name not in combos:
        available = ", ".join(combos.keys())
        raise ValueError(f"Unknown model combo '{combo_name}'. Available: {available}")
    return combos[combo_name]


def run_stress_test(
    base_url: str,
    search_path: str,
    data_source: str,
    queries: list[str],
    document_types: list[str],
    years: list[str],
    total_requests: int,
    concurrency: int,
    rerank: bool,
    dense_weight: float,
    recency_boost: bool,
    recency_weight: float,
    recency_scale_days: int,
    section_types: list[str],
    keyword_boost_short_queries: bool,
    min_chunk_size: int,
    rerank_model_page_size: int,
    limit: int,
    model: str | None,
    rerank_model: str | None = None,
    timeout: float = 120.0,
    pause: float = 0.0,
    api_key: str | None = None,
) -> dict:
    all_words = list({w for q in queries for w in q.split()} | set(DEFAULT_QUERY_WORDS))
    random.shuffle(all_words)
    unique_queries = generate_unique_queries(all_words, total_requests)

    urls: list[str] = []
    query_texts: list[str] = []
    for query in unique_queries:
        document_type = random.choice(document_types) if document_types else None
        published_year = random.choice(years) if years else None
        urls.append(
            build_search_url(
                base_url=base_url,
                search_path=search_path,
                query=query,
                data_source=data_source,
                rerank=rerank,
                dense_weight=dense_weight,
                recency_boost=recency_boost,
                recency_weight=recency_weight,
                recency_scale_days=recency_scale_days,
                section_types=section_types,
                keyword_boost_short_queries=keyword_boost_short_queries,
                min_chunk_size=min_chunk_size,
                rerank_model_page_size=rerank_model_page_size,
                limit=limit,
                model=model,
                rerank_model=rerank_model,
                document_type=document_type,
                published_year=published_year,
            )
        )
        query_texts.append(query)

    latencies: list[float] = []
    status_counts: Counter[int] = Counter()
    error_messages: Counter[str] = Counter()

    lock = threading.Lock()
    received = 0

    def _on_complete(
        future: "Future[tuple[int, float, str | None, int]]",
        idx: int,
        q_text: str,
    ) -> None:
        nonlocal received
        status, duration, error, num_results = future.result()
        with lock:
            latencies.append(duration)
            status_counts[status] += 1
            if error:
                error_messages[error] += 1
            received += 1
            results_str = f"{num_results} results" if num_results >= 0 else "error"
            print(
                f"     <- [{received}/{total_requests}] {status} {results_str} "
                f'in {duration:.2f}s  q="{q_text}"',
                flush=True,
            )

    start_time = time.perf_counter()
    workers = concurrency if pause == 0 else total_requests
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = []
        for i, (url, q_text) in enumerate(zip(urls, query_texts)):
            print(
                f'  -> [{i + 1}/{total_requests}] sending q="{q_text}"',
                flush=True,
            )
            f = executor.submit(execute_request, url, timeout, api_key)
            f.add_done_callback(
                lambda fut, idx=i, qt=q_text: _on_complete(fut, idx, qt)  # type: ignore[misc]
            )
            futures.append(f)
            if pause > 0 and i < len(urls) - 1:
                time.sleep(pause)
        for f in futures:
            f.result()
    total_time = time.perf_counter() - start_time

    latency_sorted = sorted(latencies)
    p50 = (
        latency_sorted[int(0.50 * (len(latency_sorted) - 1))] if latency_sorted else 0.0
    )
    p95 = (
        latency_sorted[int(0.95 * (len(latency_sorted) - 1))] if latency_sorted else 0.0
    )
    avg = statistics.mean(latencies) if latencies else 0.0

    return {
        "requests": total_requests,
        "concurrency": concurrency,
        "rerank": rerank,
        "total_time_sec": total_time,
        "throughput_rps": (total_requests / total_time) if total_time > 0 else 0.0,
        "latency_avg_sec": avg,
        "latency_p50_sec": p50,
        "latency_p95_sec": p95,
        "status_counts": dict(status_counts),
        "error_messages": dict(error_messages),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stress test /search endpoint.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default=None, help="API key (X-API-Key header)")
    parser.add_argument(
        "--search-path",
        default="/api/search",
        help="API search path (default: /api/search)",
    )
    parser.add_argument("--data-source", required=True)
    parser.add_argument(
        "--queries",
        default="",
        help="Extra query phrases (comma-separated). Words are merged with defaults.",
    )
    parser.add_argument("--document-types", default="")
    parser.add_argument("--years", default="")
    parser.add_argument("--total-requests", type=int, default=300)
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--rerank", type=parse_bool, default=True)
    parser.add_argument("--run-both", action="store_true")
    parser.add_argument("--dense-weight", type=float, default=0.8)
    parser.add_argument("--recency-boost", type=parse_bool, default=False)
    parser.add_argument("--recency-weight", type=float, default=0.15)
    parser.add_argument("--recency-scale-days", type=int, default=365)
    parser.add_argument("--section-types", default=",".join(DEFAULT_SECTION_TYPES))
    parser.add_argument("--keyword-boost-short-queries", type=parse_bool, default=True)
    parser.add_argument("--min-chunk-size", type=int, default=100)
    parser.add_argument("--rerank-model-page-size", type=int, default=10)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--model", default=None, help="Embedding model name")
    parser.add_argument("--rerank-model", default=None, help="Reranker model name")
    parser.add_argument(
        "--model-combo",
        default=None,
        help="Model combo from config.json (e.g. 'Azure Foundry', 'Huggingface')",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument(
        "--pause",
        type=float,
        default=1.0,
        help="Seconds to pause between requests (0 for concurrent mode)",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-json", default="")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    random.seed(args.seed)

    queries = [q.strip() for q in args.queries.split(",") if q.strip()]
    document_types = [d.strip() for d in args.document_types.split(",") if d.strip()]
    years = [y.strip() for y in args.years.split(",") if y.strip()]
    section_types = [s.strip() for s in args.section_types.split(",") if s.strip()]

    model = args.model
    rerank_model = args.rerank_model
    rerank_model_page_size = args.rerank_model_page_size

    if args.model_combo:
        combo = load_model_combo(args.model_combo)
        if not model:
            model = combo.get("embedding_model")
        if not rerank_model:
            rerank_model = combo.get("reranker_model")
        rerank_model_page_size = combo.get("rerank_model_page_size", 0)
        print(
            f"Model combo '{args.model_combo}': "
            f"model={model}, rerank_model={rerank_model}, "
            f"rerank_model_page_size={rerank_model_page_size}\n"
        )

    runs = [args.rerank]
    if args.run_both:
        runs = [True, False]

    results = []
    for rerank in runs:
        result = run_stress_test(
            base_url=args.base_url,
            search_path=args.search_path,
            data_source=args.data_source,
            queries=queries,
            document_types=document_types,
            years=years,
            total_requests=args.total_requests,
            concurrency=args.concurrency,
            rerank=rerank,
            dense_weight=args.dense_weight,
            recency_boost=args.recency_boost,
            recency_weight=args.recency_weight,
            recency_scale_days=args.recency_scale_days,
            section_types=section_types,
            keyword_boost_short_queries=args.keyword_boost_short_queries,
            min_chunk_size=args.min_chunk_size,
            rerank_model_page_size=rerank_model_page_size,
            limit=args.limit,
            model=model,
            rerank_model=rerank_model,
            timeout=args.timeout,
            pause=args.pause,
            api_key=args.api_key,
        )
        results.append(result)
        print(
            "\n=== Stress Test Result ===\n"
            f"rerank: {result['rerank']}\n"
            f"requests: {result['requests']}\n"
            f"concurrency: {result['concurrency']}\n"
            f"total_time_sec: {result['total_time_sec']:.2f}\n"
            f"throughput_rps: {result['throughput_rps']:.2f}\n"
            f"latency_avg_sec: {result['latency_avg_sec']:.2f}\n"
            f"latency_p50_sec: {result['latency_p50_sec']:.2f}\n"
            f"latency_p95_sec: {result['latency_p95_sec']:.2f}\n"
            f"status_counts: {result['status_counts']}\n"
            f"error_messages: {list(result['error_messages'].keys())[:5]}"
        )

    if args.output_json:
        with open(args.output_json, "w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2)


if __name__ == "__main__":
    main()
