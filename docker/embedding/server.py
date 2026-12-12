"""Evidence Lab embedding server: one sentence-transformers model over HTTP.

It answers the requests Evidence Lab sends to an embedding server
(pipeline/utilities/embedding_client.py), in the same form as the infinity
server it replaces, so deployments run it with their existing settings:

- POST /embeddings  {"model": ..., "input": "text" | ["text", ...]}
  -> {"object": "list", "data": [{"object": "embedding", "embedding": [...],
      "index": i}], "model": ..., "usage": {...}, "id": ..., "created": ...}
  Vectors are normalised to length 1, as infinity returns them.
- GET /health  -> {"unix": <time>}, once the model has loaded
- GET /models  -> the one model it serves

Settings (the names infinity used):
  INFINITY_MODEL_ID    the Hugging Face model to serve (required, one model)
  INFINITY_BATCH_SIZE  texts per model call (default 32)
  INFINITY_PORT        port (default 7997)
  INFINITY_HOST        address to listen on (required; the image sets 0.0.0.0,
                       every address inside its container)
"""

import os
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, List, Mapping, Optional, Union

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

DEFAULT_BATCH_SIZE = 32
DEFAULT_PORT = 7997


class Settings(BaseModel):
    model_id: str
    host: str
    batch_size: int = DEFAULT_BATCH_SIZE
    port: int = DEFAULT_PORT


def read_settings(environ: Optional[Mapping[str, str]] = None) -> Settings:
    """Read the server's settings from the environment; refuse missing or bad values."""
    env: Mapping[str, str] = os.environ if environ is None else environ
    model_id = env.get("INFINITY_MODEL_ID", "").strip()
    if not model_id:
        raise ValueError("INFINITY_MODEL_ID is not set: name the model to serve")
    if ";" in model_id:
        raise ValueError(
            f"INFINITY_MODEL_ID names several models ({model_id}); this server serves one"
        )
    host = env.get("INFINITY_HOST", "").strip()
    if not host:
        raise ValueError("INFINITY_HOST is not set: name the address to listen on")
    batch_size = int(env.get("INFINITY_BATCH_SIZE", DEFAULT_BATCH_SIZE))
    port = int(env.get("INFINITY_PORT", DEFAULT_PORT))
    if batch_size < 1:
        raise ValueError(f"INFINITY_BATCH_SIZE must be at least 1, not {batch_size}")
    return Settings(model_id=model_id, host=host, batch_size=batch_size, port=port)


class EmbeddingRequest(BaseModel):
    model: str
    input: Union[str, List[str]] = Field(...)


def load_model(model_id: str) -> Any:
    """Load a sentence-transformers model on the CPU."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_id, device="cpu")


def create_app(settings: Settings, loader=load_model) -> FastAPI:
    """Build the app. `loader` loads the model when the server starts."""
    state: dict = {}
    # One model call at a time: torch already uses every CPU core per call.
    lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        state["model"] = await run_in_threadpool(loader, settings.model_id)
        yield
        state.clear()

    app = FastAPI(title="Evidence Lab embedding server", lifespan=lifespan)

    def embed(texts: List[str]) -> tuple:
        model = state["model"]
        with lock:
            vectors = model.encode(
                texts,
                batch_size=settings.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
            tokens = model.tokenize(texts)["attention_mask"].sum().item()
        return vectors.tolist(), int(tokens)

    @app.post("/embeddings")
    async def embeddings(request: EmbeddingRequest) -> dict:
        if request.model != settings.model_id:
            raise HTTPException(
                status_code=400,
                detail=f"This server serves {settings.model_id}, not {request.model}",
            )
        texts = [request.input] if isinstance(request.input, str) else request.input
        if not texts:
            raise HTTPException(status_code=422, detail="input is empty")
        vectors, tokens = await run_in_threadpool(embed, texts)
        return {
            "object": "list",
            "data": [
                {"object": "embedding", "embedding": vector, "index": index}
                for index, vector in enumerate(vectors)
            ],
            "model": settings.model_id,
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            "id": f"embedding-{uuid.uuid4()}",
            "created": int(time.time()),
        }

    @app.get("/health")
    async def health() -> dict:
        return {"unix": time.time()}

    @app.get("/models")
    async def models() -> dict:
        return {
            "object": "list",
            "data": [
                {
                    "id": settings.model_id,
                    "object": "model",
                    "owned_by": "evidencelab",
                    "created": int(time.time()),
                    "backend": "sentence-transformers",
                    "capabilities": ["embed"],
                    "stats": {"batch_size": settings.batch_size},
                }
            ],
        }

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/docs", status_code=307)

    return app


def main(argv: List[str]) -> int:
    """Run the server. Accepts infinity's `v2` command, which deployments pass."""
    if argv not in ([], ["v2"]):
        print(
            f"Unknown arguments {argv}: run with no arguments or with v2",
            file=sys.stderr,
        )
        return 2
    import uvicorn

    settings = read_settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
