"""Provider-neutral translation of user-facing text.

``translate_text`` is the one entry point the API routes use. It maps the
requested language to an ISO code, protects citation references such as
``[12]`` and paragraph breaks from being mangled, splits long texts into
pieces that fit the provider's request cap, and reassembles the result. The
provider that translates each piece comes from
:mod:`ui.backend.services.translation_providers` and is chosen by the
``TRANSLATION_PROVIDER`` environment variable.

Translation either succeeds for every piece or fails as a whole: when the
provider raises or answers with empty text, ``translate_text`` raises
:class:`TranslationFailedError`. It never hands back the original text in
place of a translation.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional

from langchain_core.callbacks import UsageMetadataCallbackHandler
from starlette.concurrency import run_in_threadpool

from ui.backend.services.ai_daily_limit import check_ai_allowance
from ui.backend.services.llm_choice import translation_model
from ui.backend.services.llm_service import summarize_usage_metadata
from ui.backend.services.translation_providers import (
    LlmTranslationProvider,
    TranslationConfigError,
    TranslationFailedError,
    TranslationProvider,
    get_translation_provider,
)
from ui.backend.services.usage_recorder import schedule_llm_usage_recording
from ui.backend.utils.language_codes import LANGUAGE_NAMES

# Language names (lower-cased) or ISO 639-1 codes accepted from the UI, mapped
# to codes. Provider-specific spellings (Google's ``zh-CN``) are applied by
# the provider, not here.
_LANGUAGE_LOOKUP = {name.lower(): code for code, name in LANGUAGE_NAMES.items()}
_LANGUAGE_LOOKUP.update({code: code for code in LANGUAGE_NAMES})

_REF_PATTERN = r"\[(\d+)\]"
_RESTORE_REF_PATTERN = r"__\s*REF\s*_\s*(\d+)\s*__"
_PARA_MARKER = " __PARA__ "
_BR_MARKER = " __BR__ "


def resolve_language_code(language: Optional[str], default: str) -> str:
    """Map a UI language name or code to an ISO code, else ``default``."""
    if not language:
        return default
    return _LANGUAGE_LOOKUP.get(language.strip().lower(), default)


def _pack_units(units: List[str], limit: int, joiner: str) -> List[str]:
    """Greedily pack string units into chunks of at most ``limit`` characters.

    A single unit longer than ``limit`` becomes its own (oversized) chunk for
    the caller to split further.
    """
    chunks: List[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}{joiner}{unit}" if current else unit
        if not current or len(candidate) <= limit:
            current = candidate
        else:
            chunks.append(current)
            current = unit
    if current:
        chunks.append(current)
    return chunks


def _translate_piece(
    provider: TranslationProvider, source: str, target: str, piece: str
) -> str:
    """Translate one piece that fits the provider's request cap.

    A blank piece (only spaces or marker padding) has nothing to translate
    and is returned as it is. Any other piece must come back as non-empty
    text, or the whole translation fails.
    """
    if not piece.strip():
        return piece
    translated = provider.translate(piece, source, target)
    if not translated or not translated.strip():
        raise TranslationFailedError(
            f"Translation provider '{provider.name}' returned no text"
        )
    return translated


def _translate_oversized_paragraph(
    provider: TranslationProvider, source: str, target: str, chunk: str
) -> str:
    """Translate a single paragraph that alone exceeds the request cap.

    Splits on sentence ends first; a pathological single sentence is packed on
    word boundaries as a last resort.
    """
    limit = provider.max_request_chars
    out: List[str] = []
    for sentence_chunk in _pack_units(re.split(r"(?<=[.!?])\s+", chunk), limit, " "):
        if len(sentence_chunk) > limit:
            word_chunks = _pack_units(sentence_chunk.split(" "), limit, " ")
            out.extend(
                _translate_piece(provider, source, target, w) for w in word_chunks
            )
        else:
            out.append(_translate_piece(provider, source, target, sentence_chunk))
    return " ".join(out)


def _translate_protected(
    provider: TranslationProvider, source: str, target: str, protected: str
) -> str:
    """Translate protected text, keeping every request under the provider cap.

    Short texts go through in one request (the common search-result case).
    Longer texts (AI summaries) are split at paragraph markers, translated
    piece by piece, and re-joined with the marker so the restore step behaves
    exactly as in the single-request case.
    """
    limit = provider.max_request_chars
    if len(protected) <= limit:
        return _translate_piece(provider, source, target, protected)
    para_chunks = _pack_units(protected.split(_PARA_MARKER), limit, _PARA_MARKER)
    return _PARA_MARKER.join(
        (
            _translate_oversized_paragraph(provider, source, target, chunk)
            if len(chunk) > limit
            else _translate_piece(provider, source, target, chunk)
        )
        for chunk in para_chunks
    )


def _protect(text: str) -> str:
    """Replace references and newlines with markers translators leave alone."""
    protected = text
    for ref_num in set(re.findall(_REF_PATTERN, text)):
        protected = protected.replace(f"[{ref_num}]", f"__REF_{ref_num}__")
    protected = protected.replace("\n\n", _PARA_MARKER)
    return protected.replace("\n", _BR_MARKER)


def _restore(translated: str) -> str:
    """Turn markers back into references and newlines."""
    restored = re.sub(_RESTORE_REF_PATTERN, lambda m: f"[{m.group(1)}]", translated)
    restored = re.sub(r"\s*__\s*PARA\s*__\s*", "\n\n", restored)
    restored = re.sub(r"\s*__\s*BR\s*__\s*", "\n", restored)
    return restored.strip()


async def model_for(user: Any) -> Optional[str]:
    """The model this site's translations for ``user`` use; None unless the
    site translates with an AI model (``TRANSLATION_PROVIDER=llm``).

    Call it once per request and pass the result to every
    :func:`translate_text` call: with the LLM provider it reads the user's
    groups (Group Settings > LLMs).

    Raises:
        TranslationDisabledError: when ``TRANSLATION_PROVIDER=off``.
        TranslationConfigError: when the configured provider is unusable, or
            translation uses an AI model and config.json names none.
    """
    if not isinstance(get_translation_provider(), LlmTranslationProvider):
        return None
    model = await translation_model(user)
    if not model:
        raise TranslationConfigError(
            "Translation uses an AI model, but config.json names none: set "
            '"application": {"translation": {"model": "<supported_llms key>"}} '
            "or give the default model combo a summarization_model"
        )
    return model


async def translate_text(
    text: str,
    target_language: str,
    source_language: Optional[str] = None,
    *,
    model: Optional[str],
    user_id: Any = None,
    provider: Optional[TranslationProvider] = None,
) -> str:
    """Translate ``text`` into ``target_language`` with the configured provider.

    Args:
        text: Text to translate. Citation references like ``[64]`` and line
            breaks are preserved.
        target_language: Language name or ISO code; unknown values mean English.
        source_language: ISO code of the original text; ``None`` lets the
            provider detect it.
        model: The model the LLM provider translates with, from
            :func:`model_for` (once per request); ignored by other providers.
        user_id: The signed-in reader's id, or None. An LLM translation's
            usage is recorded against them.
        provider: Override the configured provider (tests).

    Raises:
        TranslationDisabledError: when ``TRANSLATION_PROVIDER=off``.
        TranslationConfigError: when the configured provider is unusable,
            or the LLM provider was given no model.
        TranslationFailedError: when the provider fails or returns empty
            text for any piece. The provider's own error is chained as the
            cause, for the server log.
    """
    if not text:
        return ""
    active = provider or get_translation_provider()
    target = resolve_language_code(target_language, "en")
    source = resolve_language_code(source_language, "auto")
    usage = None
    llm_call: Optional[LlmTranslationProvider] = None
    if isinstance(active, LlmTranslationProvider):
        # An LLM translation is an AI call: refused once the day's AI limit is
        # reached, and its usage is recorded like every other AI call's.
        if not model:
            raise TranslationConfigError(
                "Translation uses an AI model, but none was chosen for this request"
            )
        await check_ai_allowance()
        usage = UsageMetadataCallbackHandler()
        llm_call = active.for_call(model, usage)
        active = llm_call
    try:
        protected = _protect(text)
        translated = await run_in_threadpool(
            _translate_protected, active, source, target, protected
        )
        return _restore(translated)
    except TranslationFailedError:
        raise
    except Exception as exc:
        # Any provider error (HTTP refusal, timeout, LLM error) means the text
        # was not translated. The caller turns this into an error response.
        raise TranslationFailedError(
            f"Translation provider '{active.name}' failed: {exc}"
        ) from exc
    finally:
        if usage is not None and llm_call is not None:
            schedule_llm_usage_recording(
                usage=summarize_usage_metadata(usage, llm_call.model_key),
                activity_type="translation",
                query=f"Translation into {target}",
                user_id=user_id,
            )
