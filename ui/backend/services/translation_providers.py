"""Translation providers behind one project-owned interface.

Evidence Lab translates search results, AI summaries and document text on
request. The service that does the work is chosen by ``TRANSLATION_PROVIDER``:

- ``google`` (default): Google Translate's free web page
  (``translate.google.com/m``). Needs no key, but every request goes to a
  third-party service.
- ``libretranslate``: a LibreTranslate server (AGPL, self-hostable). Needs
  ``LIBRETRANSLATE_URL``; add ``LIBRETRANSLATE_API_KEY`` when the server
  requires one.
- ``llm``: the deployment's own configured LLM via ``utils.llm_factory``.
  The model is chosen per request (``llm_choice.translation_model``): the
  reader's group choice in Group Settings > LLMs, else
  ``application.translation.model`` in ``config.json``, else the default
  model combo's summary model.
- ``off``: translation is disabled. The translate endpoints answer 501.

A provider translates one piece of text that already fits its request cap.
Reference protection, paragraph chunking and language-name mapping live in
``translation_service`` and are shared by every provider, so adding a new
provider means implementing :meth:`TranslationProvider.translate` only.
"""

from __future__ import annotations

import copy
import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Mapping, Optional

import requests
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader

from ui.backend.utils.language_codes import LANGUAGE_NAMES

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER = "google"
PROVIDER_ENV = "TRANSLATION_PROVIDER"
# Chose the LLM provider's model until config.json's
# ``application.translation.model`` replaced it. A deployment that still sets
# it is told so, instead of having it ignored.
REMOVED_MODEL_ENV = "TRANSLATION_LLM_MODEL"

# Google Translate rejects requests of 5000+ characters outright. The margin
# below 5000 absorbs marker inflation and keeps every request inside the cap.
# LibreTranslate and LLMs have no such hard limit, but the same size keeps
# requests short enough to be reliable, so it is the default for all.
DEFAULT_REQUEST_CHAR_LIMIT = 4500

# Output room for an LLM translating one chunk: chunks are at most
# ``DEFAULT_REQUEST_CHAR_LIMIT`` characters, and a translation can run longer
# than its source in token terms.
_LLM_TRANSLATION_MAX_TOKENS = 4096


class TranslationError(RuntimeError):
    """A provider could not translate the text."""


class TranslationDisabledError(TranslationError):
    """Translation is switched off on this deployment."""


class TranslationConfigError(TranslationError):
    """The selected provider is missing a required setting."""


class TranslationFailedError(TranslationError):
    """The provider was asked to translate and did not return a translation.

    Raised by ``translation_service.translate_text`` when the provider raises
    or returns empty text. The API answers 502 with a short message, so a user
    who asked for French never receives the English original as if it were
    the translation.
    """


class TranslationProvider(ABC):
    """One translation backend.

    ``translate`` receives text that is already at most ``max_request_chars``
    long, with reference markers such as ``__REF_12__`` and paragraph markers
    such as ``__PARA__`` embedded; providers must return them unchanged.
    ``source`` and ``target`` are ISO 639-1 codes (``source`` may be ``auto``).
    """

    name: str = ""
    max_request_chars: int = DEFAULT_REQUEST_CHAR_LIMIT

    @abstractmethod
    def translate(self, text: str, source: str, target: str) -> str:
        """Translate ``text`` from ``source`` into ``target``."""


class GoogleTranslateProvider(TranslationProvider):
    """Google Translate through its free web page, which needs no key.

    It asks ``translate.google.com/m`` for the translation and reads it from
    the page, as the ``deep-translator`` library did before it was removed:
    every release of that library is flagged by the security advisory about
    a 2022 takeover of its PyPI account, so it could not stay.
    """

    name = "google"
    url = "https://translate.google.com/m"

    # Google's web endpoint does not accept the bare ``zh`` code.
    _CODE_OVERRIDES = {"zh": "zh-CN"}
    # The page puts the translation in one of these, depending on its version.
    _RESULT_CLASSES = ("t0", "result-container")

    def __init__(self, timeout: float = 60.0) -> None:
        self._timeout = timeout

    def _code(self, code: str) -> str:
        return self._CODE_OVERRIDES.get(code, code)

    def translate(self, text: str, source: str, target: str) -> str:
        text = text.strip()
        source, target = self._code(source), self._code(target)
        if not text or source == target:
            return text
        response = requests.get(
            self.url,
            params={"tl": target, "sl": source, "q": text},
            timeout=self._timeout,
        )
        if response.status_code == 429:
            raise TranslationError("Google Translate refused: too many requests")
        if not response.ok:
            raise TranslationError(
                f"Google Translate answered with status {response.status_code}"
            )
        page = BeautifulSoup(response.text, "html.parser")
        for css_class in self._RESULT_CLASSES:
            result = page.find("div", {"class": css_class})
            if result is not None:
                translated = result.get_text(strip=True)
                if not translated:
                    raise TranslationError(
                        "Google Translate's page held an empty translation"
                    )
                return translated
        raise TranslationError("Google Translate's page held no translation")


class LibreTranslateProvider(TranslationProvider):
    """A LibreTranslate server, self-hosted or public.

    Talks to the ``POST /translate`` endpoint directly. A self-hosted server
    needs no API key.
    """

    name = "libretranslate"

    def __init__(
        self, base_url: str, api_key: Optional[str] = None, timeout: float = 60.0
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key or None
        self._timeout = timeout

    def translate(self, text: str, source: str, target: str) -> str:
        payload = {"q": text, "source": source, "target": target, "format": "text"}
        if self._api_key:
            payload["api_key"] = self._api_key
        response = requests.post(
            f"{self._base_url}/translate", json=payload, timeout=self._timeout
        )
        response.raise_for_status()
        translated = response.json().get("translatedText")
        if not isinstance(translated, str):
            raise TranslationError("LibreTranslate response carried no translatedText")
        return translated


_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


class LlmTranslationProvider(TranslationProvider):
    """Translate with the deployment's configured LLM.

    Uses the same ``utils.llm_factory`` path as every other LLM call, so the
    model's provider and credentials are whatever ``config.json`` and the
    environment already define. Each request names its model with
    :meth:`for_call`. Temperature is pinned to 0 for faithful output.
    """

    name = "llm"

    def __init__(self) -> None:
        self._model_key: Optional[str] = None
        self._usage: Optional[Any] = None
        env = Environment(loader=FileSystemLoader(str(_PROMPTS_DIR)), autoescape=True)
        self._system_template = env.get_template("translate_system.j2")

    @property
    def model_key(self) -> Optional[str]:
        """The ``supported_llms`` key the calls use, for pricing their usage."""
        from utils.llm_factory import resolve_effective_model_key

        return resolve_effective_model_key(self._model_key)

    def for_call(self, model_key: str, usage: Any) -> "LlmTranslationProvider":
        """A copy for one request that translates with ``model_key`` (a
        ``supported_llms`` key) and adds its token usage to ``usage`` (a
        LangChain ``UsageMetadataCallbackHandler``)."""
        call = copy.copy(self)
        call._model_key = model_key
        call._usage = usage
        return call

    def translate(self, text: str, source: str, target: str) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage

        from utils.llm_factory import get_llm, message_text

        if not self._model_key:
            raise TranslationConfigError(
                "No model was chosen for this translation: ask for one with "
                "for_call()"
            )
        llm = get_llm(
            model=self._model_key,
            temperature=0.0,
            max_tokens=_LLM_TRANSLATION_MAX_TOKENS,
        )
        if self._usage is not None:
            llm = llm.with_config(callbacks=[self._usage])
        system_prompt = self._system_template.render(
            source=None if source == "auto" else LANGUAGE_NAMES.get(source, source),
            target=LANGUAGE_NAMES.get(target, target),
        )
        response = llm.invoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=text)]
        )
        translated = message_text(response).strip()
        if not translated:
            raise TranslationError("LLM returned an empty translation")
        return translated


def build_translation_provider(env: Mapping[str, str]) -> TranslationProvider:
    """Construct the provider named by ``TRANSLATION_PROVIDER`` in ``env``.

    Raises:
        TranslationDisabledError: when the provider is ``off``.
        TranslationConfigError: for an unknown name or a missing setting.
    """
    name = (env.get(PROVIDER_ENV) or DEFAULT_PROVIDER).strip().lower()
    if name == "off":
        raise TranslationDisabledError(
            f"Translation is disabled on this deployment ({PROVIDER_ENV}=off)"
        )
    if name == "google":
        return GoogleTranslateProvider()
    if name == "libretranslate":
        base_url = (env.get("LIBRETRANSLATE_URL") or "").strip()
        if not base_url:
            raise TranslationConfigError(
                f"{PROVIDER_ENV}=libretranslate requires LIBRETRANSLATE_URL"
            )
        return LibreTranslateProvider(base_url, env.get("LIBRETRANSLATE_API_KEY"))
    if name == "llm":
        if (env.get(REMOVED_MODEL_ENV) or "").strip():
            raise TranslationConfigError(
                f"{REMOVED_MODEL_ENV} is no longer read. Set the translation "
                'model in config.json as "application": {"translation": '
                '{"model": "<supported_llms key>"}}, or per group in Group '
                f"Settings > LLMs, and remove {REMOVED_MODEL_ENV}"
            )
        return LlmTranslationProvider()
    raise TranslationConfigError(
        f"Unknown {PROVIDER_ENV} '{name}'; expected google, libretranslate, llm or off"
    )


_provider: Optional[TranslationProvider] = None


def get_translation_provider() -> TranslationProvider:
    """Return the process-wide provider, building it on first use."""
    global _provider
    if _provider is None:
        _provider = build_translation_provider(os.environ)
        logger.info("Translation provider: %s", _provider.name)
    return _provider


def reset_translation_provider() -> None:
    """Forget the cached provider so the next call re-reads the environment."""
    global _provider
    _provider = None
