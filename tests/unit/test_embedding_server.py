"""Tests for docker/embedding/server.py, with a stand-in model (no torch needed)."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.unit

_SPEC = importlib.util.spec_from_file_location(
    "embedding_server",
    Path(__file__).resolve().parents[2] / "docker" / "embedding" / "server.py",
)
server = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(server)

MODEL = "intfloat/multilingual-e5-large"
HOST = "127.0.0.1"


class FakeModel:
    """Returns unnormalised vectors so the test sees the server normalise them."""

    def __init__(self):
        self.calls = []

    def encode(self, texts, batch_size, normalize_embeddings, convert_to_numpy):
        self.calls.append((list(texts), batch_size, normalize_embeddings))
        vectors = np.array([[3.0, 4.0] for _ in texts])
        if normalize_embeddings:
            vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors

    def tokenize(self, texts):
        return {"attention_mask": np.ones((len(texts), 3), dtype=int)}


def _client(model=None, batch_size=8):
    model = model or FakeModel()
    settings = server.Settings(model_id=MODEL, host=HOST, batch_size=batch_size)
    app = server.create_app(settings, loader=lambda model_id: model)
    return TestClient(app), model


def test_read_settings_when_model_and_host_set_then_defaults_for_the_rest():
    s = server.read_settings({"INFINITY_MODEL_ID": MODEL, "INFINITY_HOST": HOST})
    assert (s.model_id, s.host, s.batch_size, s.port) == (MODEL, HOST, 32, 7997)


def test_read_settings_when_values_given_then_used():
    env = {
        "INFINITY_MODEL_ID": MODEL,
        "INFINITY_HOST": HOST,
        "INFINITY_BATCH_SIZE": "8",
        "INFINITY_PORT": "8000",
    }
    s = server.read_settings(env)
    assert (s.batch_size, s.port) == (8, 8000)


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"INFINITY_HOST": HOST},
        {"INFINITY_MODEL_ID": MODEL},
        {"INFINITY_MODEL_ID": MODEL, "INFINITY_HOST": " "},
        {"INFINITY_MODEL_ID": " ", "INFINITY_HOST": HOST},
        {"INFINITY_MODEL_ID": "a;b", "INFINITY_HOST": HOST},
        {"INFINITY_MODEL_ID": MODEL, "INFINITY_HOST": HOST, "INFINITY_BATCH_SIZE": "0"},
    ],
)
def test_read_settings_when_missing_or_bad_then_refuses(env):
    with pytest.raises(ValueError):
        server.read_settings(env)


def test_embeddings_when_list_then_infinity_shaped_normalised_response():
    client, model = _client()
    with client:
        r = client.post("/embeddings", json={"model": MODEL, "input": ["a", "b"]})
    assert r.status_code == 200
    body = r.json()
    assert sorted(body) == ["created", "data", "id", "model", "object", "usage"]
    assert body["object"] == "list" and body["model"] == MODEL
    assert [d["index"] for d in body["data"]] == [0, 1]
    assert all(sorted(d) == ["embedding", "index", "object"] for d in body["data"])
    assert body["data"][0]["embedding"] == pytest.approx([0.6, 0.8])
    assert body["usage"] == {"prompt_tokens": 6, "total_tokens": 6}
    assert model.calls == [(["a", "b"], 8, True)]


def test_embeddings_when_single_string_then_one_vector():
    client, model = _client()
    with client:
        r = client.post("/embeddings", json={"model": MODEL, "input": "query: hi"})
    assert r.status_code == 200 and len(r.json()["data"]) == 1
    assert model.calls[0][0] == ["query: hi"]


def test_embeddings_when_other_model_named_then_400():
    client, _ = _client()
    with client:
        r = client.post("/embeddings", json={"model": "other/model", "input": ["a"]})
    assert r.status_code == 400 and MODEL in r.json()["detail"]


def test_embeddings_when_input_empty_then_422():
    client, _ = _client()
    with client:
        r = client.post("/embeddings", json={"model": MODEL, "input": []})
    assert r.status_code == 422


def test_health_models_and_root_when_called_then_answer():
    client, _ = _client()
    with client:
        assert "unix" in client.get("/health").json()
        assert client.get("/models").json()["data"][0]["id"] == MODEL
        r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/docs"


def test_main_when_unknown_arguments_then_refuses():
    assert server.main(["serve"]) == 2
