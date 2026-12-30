"""Integration tests for translation against a real translation service.

The unit tests in ``tests/unit/test_translation.py`` use a fake provider, so
they cannot catch real-service constraints, such as Google's hard
5000-character cap on one request, or a provider dropping the citation and
paragraph markers. These tests send real text, including an AI-summary-sized
text that must be split into pieces, to whichever provider
``TRANSLATION_PROVIDER`` selects. A provider failure raises
``TranslationFailedError``, so it fails the test instead of passing the
English text back as the translation.

CI runs them with ``TRANSLATION_PROVIDER=llm`` on the project's Azure Foundry
(see the integration job in ``.github/workflows/ci.yml``), with the model
``model_for`` chooses for a reader who isn't signed in: config.json's. Requires
outbound network access and that provider's credentials.
"""

import pytest

from ui.backend.services.translation_service import model_for, translate_text

pytestmark = pytest.mark.integration

_PARAGRAPH = (
    "The evaluation of the programme found significant improvements in school "
    "enrolment and retention, particularly for girls in rural districts [1]. "
    "Funding constraints nevertheless limited the scale-up of feeding "
    "programmes in the northern region [2].\n\n"
)


@pytest.mark.asyncio
async def test_search_chunk_sized_text_translates():
    """A typical search-result chunk translates to real French."""
    out = await translate_text(
        _PARAGRAPH.strip(), "fr", "en", model=await model_for(None)
    )

    assert out != _PARAGRAPH.strip()
    assert "évaluation" in out.lower() or "programme" in out.lower()
    assert "[1]" in out and "[2]" in out


@pytest.mark.asyncio
async def test_ai_summary_sized_text_translates_beyond_5000_chars():
    """An AI-summary-sized text (over the 5000-char cap) fully translates.

    This is the case that once failed: Google rejects requests of 5000+
    characters, and the error was swallowed, returning the original English
    text. The text is split into pieces under the cap, and every piece must
    come back translated.
    """
    long_text = "## Key findings\n\n" + _PARAGRAPH * 26
    assert len(long_text) > 5000  # sanity: must exercise the chunked path

    out = await translate_text(long_text, "fr", "en", model=await model_for(None))

    # Actually translated, not the original English.
    assert out != long_text
    assert "évaluation" in out.lower() or "scolarisation" in out.lower()
    # Citations and paragraph structure survive chunking and restore.
    assert "[1]" in out and "[2]" in out
    assert out.count("\n\n") >= 20
    # No protection markers leak into the visible text.
    assert "__" not in out
