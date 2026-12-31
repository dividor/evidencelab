"""Provider-neutral translation wrapper: language mapping, reference and
newline protection, chunking under the provider's request cap, and error
handling. Every test drives the real ``translate_text`` with a fake provider
so the behaviour is independent of Google Translate or any other backend."""

from typing import List, Tuple
from unittest.mock import patch

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from ui.backend.services.ai_daily_limit import AiDailyLimitReached
from ui.backend.services.translation_providers import (
    DEFAULT_REQUEST_CHAR_LIMIT,
    LlmTranslationProvider,
    TranslationConfigError,
    TranslationDisabledError,
    TranslationError,
    TranslationFailedError,
    TranslationProvider,
)
from ui.backend.services.translation_service import (
    _pack_units,
    resolve_language_code,
    translate_text,
)


class RecordingProvider(TranslationProvider):
    """Records every request and answers with a fixed reply or an echo."""

    name = "fake"

    def __init__(self, reply=None, limit: int = DEFAULT_REQUEST_CHAR_LIMIT):
        self.calls: List[Tuple[str, str, str]] = []
        self._reply = reply
        self.max_request_chars = limit

    def translate(self, text: str, source: str, target: str) -> str:
        self.calls.append((text, source, target))
        return self._reply if self._reply is not None else text


class FailingProvider(TranslationProvider):
    """Raises on the request numbered ``fail_on`` (1-based), else echoes."""

    name = "failing"

    def __init__(self, fail_on: int = 1, limit: int = DEFAULT_REQUEST_CHAR_LIMIT):
        self.calls = 0
        self._fail_on = fail_on
        self.max_request_chars = limit

    def translate(self, text: str, source: str, target: str) -> str:
        self.calls += 1
        if self.calls == self._fail_on:
            raise TranslationError("Google Translate refused: too many requests")
        return text


class EmptyReplyProvider(TranslationProvider):
    """Answers request number ``empty_on`` (1-based) with ``reply``, else echoes."""

    name = "empty"

    def __init__(
        self,
        reply: str = "",
        empty_on: int = 1,
        limit: int = DEFAULT_REQUEST_CHAR_LIMIT,
    ):
        self.calls = 0
        self._reply = reply
        self._empty_on = empty_on
        self.max_request_chars = limit

    def translate(self, text: str, source: str, target: str) -> str:
        self.calls += 1
        return self._reply if self.calls == self._empty_on else text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_basic_passes_codes_to_provider():
    provider = RecordingProvider(reply="Bonjour le monde")

    result = await translate_text(
        "Hello world", "french", model=None, provider=provider
    )

    assert result == "Bonjour le monde"
    assert provider.calls == [("Hello world", "auto", "fr")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_protects_references_and_newlines():
    provider = RecordingProvider(
        reply="Bonjour __REF_123__ le monde. __PARA__ C'est un test. __BR__ Merci."
    )

    result = await translate_text(
        "Hello [123] world.\n\nThis is a test.\nThanks.",
        "french",
        model=None,
        provider=provider,
    )

    assert provider.calls[0][0] == (
        "Hello __REF_123__ world. __PARA__ This is a test. __BR__ Thanks."
    )
    assert result == "Bonjour [123] le monde.\n\nC'est un test.\nMerci."


_LONG_PARAGRAPH = (
    "The evaluation found significant improvements in enrolment and retention "
    "for girls in rural districts [1]. Funding constraints limited scale-up [2]."
)
_LONG_TEXT = "\n\n".join([_LONG_PARAGRAPH] * 40)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_provider_raises_then_translation_failed():
    """A provider error fails the translation; the English text is never
    returned in its place."""
    with pytest.raises(TranslationFailedError, match="too many requests") as exc:
        await translate_text(
            "Hello world", "french", model=None, provider=FailingProvider()
        )

    assert isinstance(exc.value.__cause__, TranslationError)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_provider_raises_any_error_then_translation_failed():
    """Errors that are not TranslationError (a timeout, an LLM error) fail the
    same way, with the original error chained for the log."""

    class TimeoutProvider(TranslationProvider):
        name = "timeout"

        def translate(self, text: str, source: str, target: str) -> str:
            raise TimeoutError("read timed out")

    with pytest.raises(TranslationFailedError, match="timeout") as exc:
        await translate_text(
            "Hello world", "french", model=None, provider=TimeoutProvider()
        )

    assert isinstance(exc.value.__cause__, TimeoutError)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_a_later_chunk_fails_then_translation_failed():
    """A long text fails as a whole when any one of its chunks fails, instead
    of mixing translated and English paragraphs."""
    provider = FailingProvider(fail_on=2)

    with pytest.raises(TranslationFailedError):
        await translate_text(_LONG_TEXT, "french", "en", model=None, provider=provider)

    assert provider.calls >= 2


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["", "   "])
async def test_translate_text_when_provider_returns_empty_then_translation_failed(
    reply,
):
    provider = EmptyReplyProvider(reply=reply)

    with pytest.raises(TranslationFailedError, match="returned no text"):
        await translate_text("Hello world", "french", model=None, provider=provider)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_a_paragraph_chunk_is_empty_then_translation_failed():
    provider = EmptyReplyProvider(empty_on=2)

    with pytest.raises(TranslationFailedError, match="returned no text"):
        await translate_text(_LONG_TEXT, "french", "en", model=None, provider=provider)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_a_sentence_chunk_is_empty_then_translation_failed():
    """The oversized-paragraph path (split on sentences) checks every piece."""
    sentence = "This is a sentence about programme outcomes. "
    one_paragraph = (sentence * 10).strip()
    provider = EmptyReplyProvider(empty_on=2, limit=120)

    with pytest.raises(TranslationFailedError, match="returned no text"):
        await translate_text(
            one_paragraph, "french", "en", model=None, provider=provider
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_when_a_word_chunk_is_empty_then_translation_failed():
    """The last-resort path (one sentence longer than the cap, packed on
    words) checks every piece too."""
    one_sentence = " ".join(["word"] * 60)
    provider = EmptyReplyProvider(empty_on=2, limit=40)

    with pytest.raises(TranslationFailedError, match="returned no text"):
        await translate_text(
            one_sentence, "french", "en", model=None, provider=provider
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_empty_input_is_empty_without_a_call():
    provider = RecordingProvider()

    assert await translate_text("", "french", model=None, provider=provider) == ""
    assert provider.calls == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_translate_text_maps_names_codes_and_unknowns():
    provider = RecordingProvider()

    await translate_text("text", "spanish", model=None, provider=provider)
    await translate_text("text", "zh", model=None, provider=provider)
    await translate_text("text", "klingon", model=None, provider=provider)
    await translate_text("text", "German", "French", model=None, provider=provider)

    targets = [(c[1], c[2]) for c in provider.calls]
    assert targets == [("auto", "es"), ("auto", "zh"), ("auto", "en"), ("fr", "de")]


@pytest.mark.unit
def test_resolve_language_code_defaults():
    assert resolve_language_code(None, "auto") == "auto"
    assert resolve_language_code("Portuguese", "en") == "pt"
    assert resolve_language_code("xx", "en") == "en"


@pytest.mark.unit
def test_pack_units_respects_limit_and_order():
    assert _pack_units(["aa", "bb", "cc", "dd"], limit=7, joiner="|") == [
        "aa|bb",
        "cc|dd",
    ]


@pytest.mark.unit
def test_pack_units_oversized_unit_becomes_own_chunk():
    assert _pack_units(["x" * 20, "yy"], limit=10, joiner=" ") == ["x" * 20, "yy"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_long_text_is_translated_in_chunks_under_the_cap():
    """AI-summary-sized text is split so every request stays under the cap,
    and an identity round-trip preserves references and paragraphs."""
    provider = RecordingProvider()
    paragraph = (
        "The evaluation found significant improvements in enrolment "
        "and retention for girls in rural districts [1]. Funding "
        "constraints limited scale-up in the northern region [2]."
    )
    long_text = "## Key findings\n\n" + "\n\n".join([paragraph] * 40)
    assert len(long_text) > 5000

    result = await translate_text(
        long_text, "french", "en", model=None, provider=provider
    )

    assert len(provider.calls) > 1
    assert all(len(c[0]) <= DEFAULT_REQUEST_CHAR_LIMIT for c in provider.calls)
    assert result == long_text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_short_text_still_translated_in_a_single_request():
    provider = RecordingProvider()
    text = "A short chunk-sized text [1].\n\nSecond paragraph."

    result = await translate_text(text, "french", "en", model=None, provider=provider)

    assert len(provider.calls) == 1
    assert result == text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_single_oversized_paragraph_is_split_on_sentences():
    provider = RecordingProvider()
    sentence = "This is a fairly long sentence about programme outcomes. "
    one_paragraph = (
        sentence * ((DEFAULT_REQUEST_CHAR_LIMIT // len(sentence)) + 5)
    ).strip()
    assert len(one_paragraph) > DEFAULT_REQUEST_CHAR_LIMIT

    result = await translate_text(
        one_paragraph, "french", "en", model=None, provider=provider
    )

    assert len(provider.calls) > 1
    assert all(len(c[0]) <= DEFAULT_REQUEST_CHAR_LIMIT for c in provider.calls)
    assert result == one_paragraph


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chunking_honours_a_provider_specific_cap():
    """The wrapper reads the cap from the provider, not from a constant."""
    provider = RecordingProvider(limit=60)
    text = "\n\n".join(["Sentence number %d of the summary." % i for i in range(12)])

    result = await translate_text(text, "french", "en", model=None, provider=provider)

    assert len(provider.calls) > 1
    assert all(len(c[0]) <= 60 for c in provider.calls)
    assert result == text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_disabled_provider_propagates(monkeypatch):
    """``TRANSLATION_PROVIDER=off`` is a deployment decision, reported as
    disabled (501), not as a failed translation (502)."""
    from ui.backend.services import translation_providers

    monkeypatch.setenv("TRANSLATION_PROVIDER", "off")
    translation_providers.reset_translation_provider()

    with pytest.raises(TranslationDisabledError):
        await translate_text("Hello", "french", model=None)
    translation_providers.reset_translation_provider()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_misconfigured_provider_propagates(monkeypatch):
    from ui.backend.services import translation_providers

    monkeypatch.setenv("TRANSLATION_PROVIDER", "libretranslate")
    monkeypatch.delenv("LIBRETRANSLATE_URL", raising=False)
    translation_providers.reset_translation_provider()

    with pytest.raises(TranslationConfigError):
        await translate_text("Hello", "french", model=None)
    translation_providers.reset_translation_provider()


# ---------------------------------------------------------------------------
# The daily AI limit and usage recording (LLM translation only)
# ---------------------------------------------------------------------------


class _CountingLlmProvider(LlmTranslationProvider):
    """The real LLM provider, with its model call counted."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def translate(self, text, source, target):
        self.calls += 1
        return super().translate(text, source, target)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_llm_translation_when_ai_limit_reached_then_refused_without_a_call(
    ai_limit_reached,
):
    provider = _CountingLlmProvider()
    with pytest.raises(AiDailyLimitReached):
        await translate_text("Hello", "fr", model="nova-2-lite", provider=provider)
    assert provider.calls == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_other_translation_when_ai_limit_reached_then_still_translates(
    ai_limit_reached,
):
    provider = RecordingProvider(reply="Bonjour")
    assert (
        await translate_text("Hello", "fr", model=None, provider=provider) == "Bonjour"
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_llm_translation_records_its_token_usage(monkeypatch):
    monkeypatch.delenv("AI_DAILY_COST_LIMIT_USD", raising=False)
    reply = AIMessage(
        content="Bonjour",
        usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
        response_metadata={"model_name": "amazon.nova-2-lite-v1:0"},
    )
    model = GenericFakeChatModel(messages=iter([reply]))
    recorded = []
    monkeypatch.setattr(
        "ui.backend.services.translation_service.schedule_llm_usage_recording",
        lambda **kwargs: recorded.append(kwargs),
    )
    with patch("utils.llm_factory.get_llm", return_value=model) as get_llm:
        result = await translate_text(
            "Hello",
            "fr",
            model="nova-2-lite",
            user_id="reader-1",
            provider=LlmTranslationProvider(),
        )

    assert result == "Bonjour"
    assert get_llm.call_args.kwargs["model"] == "nova-2-lite"
    assert len(recorded) == 1
    assert recorded[0]["activity_type"] == "translation"
    assert recorded[0]["user_id"] == "reader-1"
    assert recorded[0]["usage"] == {
        "llm_model": "nova-2-lite",
        "prompt_tokens": 120,
        "completion_tokens": 30,
    }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_other_translation_records_no_usage(monkeypatch):
    recorded = []
    monkeypatch.setattr(
        "ui.backend.services.translation_service.schedule_llm_usage_recording",
        lambda **kwargs: recorded.append(kwargs),
    )
    await translate_text(
        "Hello", "fr", model=None, provider=RecordingProvider(reply="Bonjour")
    )
    assert recorded == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_llm_translation_when_no_model_given_then_config_error_without_a_call():
    provider = _CountingLlmProvider()
    with pytest.raises(TranslationConfigError, match="none was chosen"):
        await translate_text("Hello", "fr", model=None, provider=provider)
    assert provider.calls == 0


# ---------------------------------------------------------------------------
# Choosing the model for a request (model_for)
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.asyncio
async def test_model_for_when_provider_is_not_an_llm_then_none_without_reading_groups(
    monkeypatch,
):
    from ui.backend.services import translation_service

    async def no_group_lookup(_user):
        raise AssertionError("groups were read for a non-LLM provider")

    monkeypatch.setattr(
        translation_service, "get_translation_provider", lambda: RecordingProvider()
    )
    monkeypatch.setattr(translation_service, "translation_model", no_group_lookup)
    assert await translation_service.model_for(object()) is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_model_for_when_llm_provider_then_the_readers_model(monkeypatch):
    from ui.backend.services import translation_service

    reader = object()
    seen = []

    async def chosen(user):
        seen.append(user)
        return "nova-pro"

    monkeypatch.setattr(
        translation_service, "get_translation_provider", LlmTranslationProvider
    )
    monkeypatch.setattr(translation_service, "translation_model", chosen)
    assert await translation_service.model_for(reader) == "nova-pro"
    assert seen == [reader]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_model_for_when_llm_provider_and_config_names_no_model_then_config_error(
    monkeypatch,
):
    from ui.backend.services import translation_service

    async def none_configured(_user):
        return None

    monkeypatch.setattr(
        translation_service, "get_translation_provider", LlmTranslationProvider
    )
    monkeypatch.setattr(translation_service, "translation_model", none_configured)
    with pytest.raises(TranslationConfigError, match="application"):
        await translation_service.model_for(None)
