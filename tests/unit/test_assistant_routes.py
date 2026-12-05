"""Unit tests for research assistant API routes."""

import json
import sys
import uuid
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from starlette.requests import Request

pytestmark = pytest.mark.usefixtures("one_data_source")

# ---------------------------------------------------------------------------
# Mock the heavy transitive imports that assistant routes pull in.
# assistant_service -> assistant_graph -> search -> google.cloud
#
# We temporarily install lightweight mocks, import the modules we need,
# then IMMEDIATELY clean up so later test modules see the real modules.
# ---------------------------------------------------------------------------
_mock_service = ModuleType("ui.backend.services.assistant_service")


async def _noop_stream(*args, **kwargs):
    yield {"type": "done", "messageId": "msg-1"}


_mock_service.stream_research_response = _noop_stream

# Mock search module since assistant_graph imports search_chunks
_mock_search_rt = ModuleType("ui.backend.services.search")
_mock_search_rt.search_chunks = MagicMock(return_value=[])

# assistant_service mock must persist because test methods lazily import
# from ui.backend.routes.assistant which needs it.
sys.modules.setdefault("ui.backend.services.assistant_service", _mock_service)

# search mock is only needed to satisfy transitive imports; clean it up
# immediately after to avoid leaking to other test modules.
_saved_search_rt = sys.modules.get("ui.backend.services.search")
sys.modules.setdefault("ui.backend.services.search", _mock_search_rt)

from ui.backend.auth.schemas import AssistantChatRequest  # noqa: E402
from ui.backend.utils.app_limits import limiter  # noqa: E402

# Immediately restore search in sys.modules so other test files are not
# affected.
if _saved_search_rt is not None:
    sys.modules["ui.backend.services.search"] = _saved_search_rt
else:
    sys.modules.pop("ui.backend.services.search", None)

# Also clean up the package attribute set by the import machinery.
import ui.backend.services as _svc_pkg_rt  # noqa: E402

try:
    delattr(_svc_pkg_rt, "search")
except AttributeError:
    pass

# Disable rate limiting for tests
limiter.enabled = False

_test_app = FastAPI()


@pytest.fixture(autouse=True)
def route_citation_model(monkeypatch):
    from pipeline.db import config as db_config
    from ui.backend.routes import assistant

    monkeypatch.setattr(
        assistant,
        "config_defaults",
        lambda: {
            job: next(iter(db_config.SUPPORTED_LLMS), None)
            for job in (assistant.CITATION_CHECK, assistant.BRIEF)
        },
    )


def _make_request(method: str = "POST", path: str = "/") -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": [],
        "client": ("testclient", 1234),
        "app": _test_app,
    }
    return Request(scope)


class TestAssistantChatRequest:
    """Tests for the AssistantChatRequest schema used by the route."""

    def test_valid_request(self):
        req = AssistantChatRequest(query="What is food security?")
        assert req.query == "What is food security?"

    def test_request_with_all_fields(self):
        req = AssistantChatRequest(
            query="Tell me about nutrition",
            thread_id=str(uuid.uuid4()),
            data_source="test_collection",
            assistant_model_config={
                "model": "gpt-4.1-mini",
                "max_tokens": 2000,
                "temperature": 0.2,
            },
        )
        assert req.data_source == "test_collection"
        assert req.assistant_model_config.model == "gpt-4.1-mini"

    def test_search_settings_when_combo_fields_sent_then_kept(self):
        req = AssistantChatRequest(
            query="q",
            reranker_model="jina",
            search_settings={
                "dense_weight": 0.8,
                "rerank_model_page_size": 10,
                "embedding_model": "e5_large",
            },
        )

        assert req.search_settings.model_dump(exclude_none=True) == {
            "dense_weight": 0.8,
            "rerank_model_page_size": 10,
            "embedding_model": "e5_large",
        }

    def test_rerank_model_page_size_when_zero_then_rejected(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            AssistantChatRequest(
                query="q", search_settings={"rerank_model_page_size": 0}
            )

    def test_query_too_long(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            AssistantChatRequest(query="x" * 5001)


class TestStreamAssistantChat:
    """Tests for the /assistant/chat/stream endpoint."""

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_returns_streaming_response(self, mock_stream):
        """The endpoint should return a StreamingResponse."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "phase", "phase": "planning"}
            yield {"type": "plan", "queries": ["test query"]}
            yield {"type": "phase", "phase": "synthesizing"}
            yield {"type": "token", "token": "Result text"}
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="What is food security?")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        assert response.media_type == "text/event-stream"
        assert response.headers.get("Cache-Control") == "no-cache"

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_sse_event_format(self, mock_stream):
        """SSE events should be formatted as 'data: {...}\\n\\n'."""
        events = [
            {"type": "phase", "phase": "planning"},
            {"type": "done", "messageId": "msg-1"},
        ]

        async def mock_gen(*args, **kwargs):
            for e in events:
                yield e

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        # Collect all chunks from the streaming response
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)

        # Each chunk should be "data: {json}\n\n"
        for chunk in chunks:
            assert chunk.startswith("data: ")
            assert chunk.endswith("\n\n")
            # The JSON should parse
            data = json.loads(chunk[len("data: ") : -2])
            assert "type" in data

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_model_config(self, mock_stream, monkeypatch):
        """Model config should be extracted and passed to the service."""
        from pipeline.db import config as db_config

        # The route accepts only a model config.json lists, within its budget.
        monkeypatch.setattr(
            db_config,
            "SUPPORTED_LLMS",
            {"gpt-4.1-mini": {"model": "gpt-4.1-mini", "provider": "azure_foundry"}},
        )
        monkeypatch.setattr(
            db_config,
            "UI_MODEL_COMBOS",
            {"A": {"assistant_model": {"model": "gpt-4.1-mini", "max_tokens": 2000}}},
        )

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(
            query="test",
            assistant_model_config={
                "model": "gpt-4.1-mini",
                "max_tokens": 2000,
                "temperature": 0.5,
            },
        )

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        # Must consume the response body to trigger the event generator
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)

        # Verify stream_research_response was called with the right params
        mock_stream.assert_called_once()
        call_kwargs = mock_stream.call_args[1]
        assert call_kwargs["model_key"] == "gpt-4.1-mini"
        assert call_kwargs["temperature"] == 0.5
        assert call_kwargs["max_tokens"] == 2000

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_target_words(self, mock_stream):
        """A length target reaches the service alongside the model config."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test", deep_research=True, target_words=300)
        response = await stream_assistant_chat(
            request=request, body=body, user=None, session=None
        )
        async for _chunk in response.body_iterator:
            pass

        assert mock_stream.call_args[1]["target_words"] == 300

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_target_words_defaults_to_none(self, mock_stream):
        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        response = await stream_assistant_chat(
            request=request,
            body=AssistantChatRequest(query="test"),
            user=None,
            session=None,
        )
        async for _chunk in response.body_iterator:
            pass

        assert mock_stream.call_args[1]["target_words"] is None

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_handles_stream_error(self, mock_stream):
        """Errors during streaming should yield error events."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "phase", "phase": "planning"}
            raise RuntimeError("LLM failed")

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat
        from ui.backend.utils.errors import STREAM_FAILED_DETAIL

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)

        # Last event is an error with a fixed message: the raw text can name
        # servers, deployments or SQL, so it goes to the log only.
        last_data = json.loads(chunks[-1][len("data: ") : -2])
        assert last_data["type"] == "error"
        assert last_data["error"] == STREAM_FAILED_DETAIL
        assert "LLM failed" not in last_data["error"]


class TestSSEEventTypes:
    """Tests for all SSE event types emitted by the stream."""

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_all_event_types(self, mock_stream):
        """Verify all event types are properly serialized."""
        events = [
            {"type": "phase", "phase": "planning"},
            {"type": "plan", "queries": ["q1", "q2"]},
            {"type": "phase", "phase": "searching"},
            {"type": "search_status", "query": "q1", "result_count": 15},
            {"type": "phase", "phase": "synthesizing"},
            {"type": "token", "token": "The answer is..."},
            {
                "type": "sources",
                "sources": [
                    {
                        "chunkId": "c1",
                        "docId": "d1",
                        "title": "Doc",
                        "text": "T",
                        "score": 0.9,
                    }
                ],
            },
            {"type": "phase", "phase": "reflecting"},
            {"type": "done", "messageId": "msg-1"},
        ]

        async def mock_gen(*args, **kwargs):
            for e in events:
                yield e

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)

        assert len(chunks) == len(events)

        # Verify each event type
        parsed_events = [json.loads(c[len("data: ") : -2]) for c in chunks]
        types = [e["type"] for e in parsed_events]

        assert "phase" in types
        assert "plan" in types
        assert "search_status" in types
        assert "token" in types
        assert "sources" in types
        assert "done" in types

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_synthesis_text_tracked_for_persistence(self, mock_stream):
        """The event_generator should track token text for persistence."""
        events = [
            {"type": "token", "token": "Research findings..."},
            {
                "type": "sources",
                "sources": [{"chunkId": "c1", "docId": "d1", "title": "D"}],
            },
            {"type": "done", "messageId": "msg-1"},
        ]

        async def mock_gen(*args, **kwargs):
            for e in events:
                yield e

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk)

        # All events should be streamed without error
        parsed = [json.loads(c[len("data: ") : -2]) for c in chunks]
        types = [e["type"] for e in parsed]
        assert types == ["token", "sources", "done"]

        # The token text should appear in the streamed token event
        token_event = parsed[0]
        assert token_event["token"] == "Research findings..."


class TestSearchSettingsPassthrough:
    """Tests for search_settings being forwarded to the service layer."""

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_search_settings(self, mock_stream):
        """Search settings from the request should reach the service."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(
            query="test",
            search_settings={
                "dense_weight": 0.6,
                "recency_boost": True,
                "min_chunk_size": 200,
            },
        )

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        # Consume response to trigger the event generator
        async for _ in response.body_iterator:
            pass

        mock_stream.assert_called_once()
        call_kwargs = mock_stream.call_args[1]
        settings = call_kwargs.get("search_settings")
        assert settings is not None
        assert settings["dense_weight"] == 0.6
        assert settings["recency_boost"] is True
        assert settings["min_chunk_size"] == 200

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_no_search_settings(self, mock_stream):
        """When no search_settings given, None should be passed."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        assert call_kwargs.get("search_settings") is None

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_reranker_model(self, mock_stream):
        """reranker_model from request should reach the service."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(
            query="test",
            reranker_model="cohere-rerank-v3",
        )

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        assert call_kwargs.get("reranker_model") == "cohere-rerank-v3"

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_system_prompt_override(self, mock_stream):
        """system_prompt_override should be passed to the service (None for anon)."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        # Without a user/session, group prompt resolves to None
        assert call_kwargs.get("system_prompt_override") is None

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_conversation_history_for_anon(self, mock_stream):
        """Client-sent conversation_history should be forwarded for anon users."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        history = [
            {"role": "user", "content": "What is food security?"},
            {
                "role": "assistant",
                "content": "Food security is...",
                "sources": [
                    {"index": 1, "dataSource": "uneg", "text": "Untrusted text"}
                ],
            },
        ]
        body = AssistantChatRequest(
            query="Tell me more",
            conversation_history=history,
        )

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        conv = call_kwargs.get("conversation_messages")
        assert conv is not None
        assert len(conv) == 2
        assert conv[0]["role"] == "user"
        assert conv[1]["content"] == "Food security is..."
        assert "sources" not in conv[1]

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_no_conversation_history_when_absent(self, mock_stream):
        """Without conversation_history, conversation_messages should be empty."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(query="test")

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        conv = call_kwargs.get("conversation_messages")
        assert conv == []

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_passes_field_boost_settings(self, mock_stream):
        """field_boost settings should reach the service via search_settings."""

        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        from ui.backend.routes.assistant import stream_assistant_chat

        request = _make_request(path="/assistant/chat/stream")
        body = AssistantChatRequest(
            query="test",
            search_settings={
                "field_boost_enabled": True,
                "field_boost_fields": {"country": 0.5},
                "dense_weight": 0.7,
            },
        )

        response = await stream_assistant_chat(
            request=request,
            body=body,
            user=None,
            session=None,
        )

        async for _ in response.body_iterator:
            pass

        call_kwargs = mock_stream.call_args[1]
        settings = call_kwargs.get("search_settings")
        assert settings is not None
        assert settings["field_boost_enabled"] is True
        assert settings["field_boost_fields"] == {"country": 0.5}
        assert settings["dense_weight"] == 0.7


class TestMessageToHistoryEntry:
    """Tests for _message_to_history_entry — the pure shape mapper used by
    _load_conversation_history when projecting ConversationMessage rows
    onto the history dict that the agent consumes.
    """

    def _import_helper(self):
        # Imported lazily so the module-level mocks at the top of this
        # file are in place when ui.backend.routes.assistant is first
        # imported by other tests.
        from ui.backend.routes.assistant import _message_to_history_entry

        return _message_to_history_entry

    def test_user_entry_never_has_sources(self):
        helper = self._import_helper()
        msg = MagicMock(
            role="user", content="hello", sources={"citations": [{"index": 1}]}
        )
        entry = helper(msg)
        assert entry == {"role": "user", "content": "hello"}

    def test_assistant_entry_with_citations(self):
        helper = self._import_helper()
        citations = [{"index": 1, "title": "T1"}, {"index": 2, "title": "T2"}]
        msg = MagicMock(
            role="assistant", content="answer", sources={"citations": citations}
        )
        entry = helper(msg)
        assert entry == {"role": "assistant", "content": "answer", "sources": citations}

    def test_assistant_entry_with_no_sources_column(self):
        helper = self._import_helper()
        msg = MagicMock(role="assistant", content="answer", sources=None)
        entry = helper(msg)
        # No sources key at all — keeps the wire shape minimal.
        assert entry == {"role": "assistant", "content": "answer"}

    def test_assistant_entry_with_empty_citations_list(self):
        helper = self._import_helper()
        msg = MagicMock(role="assistant", content="answer", sources={"citations": []})
        entry = helper(msg)
        assert entry == {"role": "assistant", "content": "answer"}

    def test_assistant_entry_with_non_dict_sources_column(self):
        helper = self._import_helper()
        # Defensive: legacy rows may have stored a different shape.
        msg = MagicMock(role="assistant", content="answer", sources={"foo": "bar"})
        entry = helper(msg)
        assert entry == {"role": "assistant", "content": "answer"}


@pytest.mark.asyncio
@pytest.mark.parametrize("owned", [True, False])
async def test_conversation_history_requires_thread_ownership(owned):
    from ui.backend.auth.models import ConversationThread
    from ui.backend.routes import assistant

    user = SimpleNamespace(id=uuid.uuid4())
    thread_id = uuid.uuid4()
    message = SimpleNamespace(role="user", content="School meals in Cambodia")
    result = MagicMock()
    result.scalar_one_or_none.return_value = (
        SimpleNamespace(messages=[message]) if owned else None
    )
    session = SimpleNamespace(execute=AsyncMock(return_value=result))
    request = AssistantChatRequest(query="Tell me more", thread_id=str(thread_id))
    with (
        patch.object(assistant, "_USER_MODULE", True),
        patch.object(assistant, "ConversationThread", ConversationThread, create=True),
    ):
        if owned:
            assert await assistant._load_conversation_history(
                request, user, session
            ) == [{"role": "user", "content": message.content}]
        else:
            with pytest.raises(HTTPException) as exc:
                await assistant._load_conversation_history(request, user, session)
            assert exc.value.status_code == 404
    clause = session.execute.await_args.args[0].whereclause
    assert "conversation_threads.user_id" in str(clause)
    assert set(clause.compile().params.values()) == {thread_id, user.id}


class TestStreamAssistantChatBriefSection:
    """A Brief section sends its prompt parts; the API writes the prompt."""

    @pytest.mark.parametrize("written, persists", [(True, True), (False, False)])
    def test_only_written_sections_are_saved_as_conversation_turns(
        self, monkeypatch, written, persists
    ):
        from ui.backend.routes import assistant

        monkeypatch.setattr(assistant, "_USER_MODULE", True)
        event = {"type": "done", "section_written": written}
        assert assistant._should_persist(event, object(), object()) is persists

    _SECTION = {
        "outline": [
            {"title": "Context", "level": 1},
            {"title": "Findings", "level": 1, "content": "Done text [1]."},
        ],
        "current": 1,
        "mode": "update",
        "topic": "school meals",
        "draft": "Attendance rose [1]. " * 400,
    }

    async def _run(self, body):
        from ui.backend.routes.assistant import stream_assistant_chat

        response = await stream_assistant_chat(
            request=_make_request(path="/assistant/chat/stream"),
            body=body,
            user=None,
            session=None,
        )
        async for _chunk in response.body_iterator:
            pass

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.schedule_llm_usage_recording")
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_stream_when_brief_section_then_research_gets_the_structured_section(
        self, mock_stream, mock_usage
    ):
        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1", "usage": {"tokens": 1}}

        mock_stream.return_value = mock_gen()
        body = AssistantChatRequest(
            query="Findings",
            deep_research=True,
            usage_context="brief",
            activity_id="act-1",
            brief_section=self._SECTION,
        )
        assert len(self._SECTION["draft"]) > 5000

        await self._run(body)

        assert mock_stream.call_args.kwargs["query"] == "Findings"
        assert mock_stream.call_args.kwargs["brief_section"] == body.brief_section
        assert (
            "finished section in clear prose"
            in mock_stream.call_args.kwargs["brief_section_prompt"]
        )
        assert (
            mock_stream.call_args.kwargs["initial_search_query"]
            == "Findings school meals"
        )
        # The Activity row is labelled with the heading, not the prompt.
        assert mock_usage.call_args[1]["query"] == "Findings"

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_stream_when_page_sends_voice_text_then_refused(self, mock_stream):
        section = {**self._SECTION, "voice_instructions": "Plain English."}
        body = AssistantChatRequest(
            query="Findings", deep_research=True, brief_section=section
        )

        with pytest.raises(HTTPException) as err:
            await self._run(body)

        assert err.value.status_code == 400
        assert "Reload" in err.value.detail
        mock_stream.assert_not_called()

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_stream_when_voice_profile_signed_out_then_refused(self, mock_stream):
        section = {**self._SECTION, "voice_profile_id": str(uuid.uuid4())}
        body = AssistantChatRequest(
            query="Findings", deep_research=True, brief_section=section
        )

        with pytest.raises(HTTPException) as err:
            await self._run(body)

        assert err.value.status_code == 400
        assert "Sign in" in err.value.detail
        mock_stream.assert_not_called()

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.schedule_llm_usage_recording")
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_stream_when_brief_survey_then_research_gets_written_prompt(
        self, mock_stream, mock_usage
    ):
        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1", "usage": {"tokens": 1}}

        mock_stream.return_value = mock_gen()
        instructions = "x" * 5000
        body = AssistantChatRequest(
            query="School meals",
            deep_research=True,
            usage_context="brief",
            activity_id="act-1",
            brief_survey={"topic": "School meals", "instructions": instructions},
        )

        await self._run(body)

        query = mock_stream.call_args[1]["query"]
        assert query.startswith("Research the document library")
        assert query.endswith(instructions)
        assert mock_stream.call_args.kwargs["initial_search_query"] == "School meals"
        assert mock_stream.call_args.kwargs["brief_section_prompt"] is None
        assert mock_stream.call_args.kwargs["survey_only"] is True
        assert mock_stream.call_args.kwargs["check_citations"] is False
        assert mock_stream.call_args.kwargs["citation_model_key"] is None
        # The Activity row is labelled with the topic, not the prompt.
        assert mock_usage.call_args[1]["query"] == "School meals"

    @pytest.mark.asyncio
    @patch("ui.backend.routes.assistant.stream_research_response")
    async def test_stream_when_no_brief_section_then_question_passes_through(
        self, mock_stream
    ):
        async def mock_gen(*args, **kwargs):
            yield {"type": "done", "messageId": "msg-1"}

        mock_stream.return_value = mock_gen()

        await self._run(AssistantChatRequest(query="What works?"))

        assert mock_stream.call_args[1]["query"] == "What works?"
