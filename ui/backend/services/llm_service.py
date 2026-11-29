"""
LLM Service for generating AI summaries using LangChain
"""

import html
import json
import logging
import re
import uuid as uuid_mod
from pathlib import Path
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage, SystemMessage

from ui.backend.services.agent_passages import passage_for_agent
from utils.llm_factory import get_llm, message_text, resolve_effective_model_key
from utils.tracing import get_trace_recorder

logger = logging.getLogger(__name__)


def summarize_usage_metadata(
    handler: UsageMetadataCallbackHandler,
    model_key: Optional[str],
) -> Dict[str, Any]:
    """Collapse a ``UsageMetadataCallbackHandler`` into activity-log fields.

    The handler accumulates per-model usage as a nested dict; we sum
    across whichever models the LLM reported (typically just one) so a
    single PATCH call carries the totals plus the ``supported_llms`` key of
    the model the call used. That key is what the usage is priced by, so
    ``model_key`` is resolved to it whether the caller named the model by
    key, by the provider's model id, or not at all (the default model).
    """
    payload: Dict[str, Any] = {}
    llm_key = resolve_effective_model_key(model_key)
    if llm_key:
        payload["llm_model"] = llm_key
    try:
        per_model = handler.usage_metadata or {}
    except Exception:  # pragma: no cover - handler API surface
        per_model = {}
    if not per_model:
        return payload
    prompt = sum(int(v.get("input_tokens", 0) or 0) for v in per_model.values())
    completion = sum(int(v.get("output_tokens", 0) or 0) for v in per_model.values())
    if prompt:
        payload["prompt_tokens"] = prompt
    if completion:
        payload["completion_tokens"] = completion
    return payload


def get_trace_url(run_id: uuid_mod.UUID) -> Optional[str]:
    """Link to the trace of ``run_id`` from the configured tracing backend.

    ``None`` when tracing is off or the backend cannot build a link.
    """
    try:
        return get_trace_recorder().trace_url(run_id)
    except Exception as exc:
        logger.debug("Could not build trace URL: %s", exc)
        return None


# Initialize Jinja2 environment for prompt templates
PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
jinja_env = Environment(loader=FileSystemLoader(str(PROMPTS_DIR)), autoescape=True)

# Load templates at module level
_system_template = jinja_env.get_template("ai_summary_system.j2")
_user_template = jinja_env.get_template("ai_summary_user.j2")
_brief_outline_system_template = jinja_env.get_template("brief_outline_system.j2")
_brief_outline_user_template = jinja_env.get_template("brief_outline_user.j2")
_brief_revise_system_template = jinja_env.get_template("brief_revise_system.j2")
_brief_revise_user_template = jinja_env.get_template("brief_revise_user.j2")


def default_summary_prompt() -> str:
    return _system_template.render()


def _prompt_results(
    results: List[Dict[str, Any]], max_results: int
) -> List[Dict[str, Any]]:
    """The top ``max_results`` results as the summary model reads them.

    Each passage loses the report's own paragraph numbers ("118. "), footnote
    markers ("[^5]") and bracketed references ("[12]"), which models cite as if
    they were result numbers. The results passed in are not changed, so the
    page, the References list and exports keep the report's own text.
    """
    return [
        {**result, "text": passage_for_agent(result["text"])}
        for result in results[:max_results]
    ]


def render_prompt(
    query: str,
    results: List[Dict[str, Any]],
    max_results: int = 20,
    system_prompt_override: str | None = None,
) -> str:
    """
    Render the full prompt for debugging/transparency purposes.

    Args:
        query: The search query string
        results: List of search results
        max_results: Maximum number of results to include
        system_prompt_override: Optional custom system prompt (from group settings)

    Returns:
        The fully rendered prompt text with system and user messages
    """
    # Limit to top N results, as the model reads them
    top_results = _prompt_results(results, max_results)

    # Render prompts from templates (use override if provided)
    system_prompt = system_prompt_override or default_summary_prompt()
    user_prompt = _user_template.render(query=query, results=top_results)

    # Combine into full prompt
    full_prompt = f"SYSTEM MESSAGE:\n{system_prompt}\n\nUSER MESSAGE:\n{user_prompt}"

    return full_prompt


async def stream_ai_summary(
    query: str,
    results: List[Dict[str, Any]],
    max_results: int = 20,
    model_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    system_prompt_override: str | None = None,
):
    """
    Stream an AI summary of search results token by token.

    Args:
        query: The search query string
        results: List of search results (dictionaries with title, organization, text, etc.)
        max_results: Maximum number of results to include in the prompt (default: 20)
        system_prompt_override: Optional custom system prompt (from group settings)

    Yields:
        Individual tokens as they are generated by the LLM.
        The *last* yielded item is a dict with metadata including
        ``trace_url`` when LLM tracing is active.
    """
    try:
        # Limit to top N results, as the model reads them
        top_results = _prompt_results(results, max_results)

        # Render prompts from templates (use override if provided)
        system_prompt = system_prompt_override or default_summary_prompt()
        user_prompt = _user_template.render(query=query, results=top_results)

        logger.info(
            f"Streaming AI summary for query: '{query}' using {len(top_results)} results"
        )

        # Log the prompts
        logger.info("=" * 80)
        logger.info("AI Summary Request (Streaming)")
        logger.info("=" * 80)
        logger.info("SYSTEM PROMPT:")
        logger.info(system_prompt)
        logger.info("-" * 80)
        logger.info("USER PROMPT:")
        logger.info(user_prompt)
        logger.info("=" * 80)

        # Get LLM instance
        llm = get_llm(model=model_key, temperature=temperature, max_tokens=max_tokens)

        # Use LangChain's astream for async streaming
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        # A run id lets the tracing backend correlate this call with a trace
        recorder = get_trace_recorder()
        run_id = recorder.start_run()
        usage_handler = UsageMetadataCallbackHandler()
        config: Dict[str, Any] = {"callbacks": [usage_handler, *recorder.callbacks()]}
        if run_id:
            config["run_id"] = run_id

        # Stream tokens from the LLM
        accumulated = ""
        async for chunk in llm.astream(
            messages, config=config  # type: ignore[arg-type]
        ):
            token = message_text(chunk)
            if token:
                accumulated += token
                yield token

        logger.info(f"✓ Streamed AI summary ({len(accumulated)} chars)")

        # Yield metadata dict as final item (picked up by the route layer)
        metadata: Dict[str, Any] = summarize_usage_metadata(usage_handler, model_key)
        if run_id:
            trace_url = get_trace_url(run_id)
            if trace_url:
                metadata["trace_url"] = trace_url
        if metadata:
            yield metadata

    except Exception as e:
        logger.error(f"Error streaming AI summary: {e}", exc_info=True)
        raise


async def generate_ai_summary(
    query: str,
    results: List[Dict[str, Any]],
    max_results: int = 20,
    model_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    system_prompt_override: str | None = None,
) -> str:
    """
    Generate an AI summary of search results using LangChain + HuggingFace Inference API.

    Args:
        query: The search query string
        results: List of search results (dictionaries with title, organization, text, etc.)
        max_results: Maximum number of results to include in the prompt (default: 20)
        system_prompt_override: Optional custom system prompt (from group settings)

    Returns:
        Generated summary text
    """
    summary, _ = await generate_ai_summary_with_usage(
        query=query,
        results=results,
        max_results=max_results,
        model_key=model_key,
        temperature=temperature,
        max_tokens=max_tokens,
        system_prompt_override=system_prompt_override,
    )
    return summary


async def generate_ai_summary_with_usage(
    query: str,
    results: List[Dict[str, Any]],
    max_results: int = 20,
    model_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    system_prompt_override: str | None = None,
) -> tuple[str, Dict[str, Any]]:
    """Generate an AI summary and return ``(summary, usage_metadata)``.

    ``usage_metadata`` carries the same shape emitted by the streaming
    endpoint: ``llm_model``, ``prompt_tokens``, ``completion_tokens``
    when the provider reports usage.
    """
    try:
        # Limit to top N results, as the model reads them
        top_results = _prompt_results(results, max_results)

        # Render prompts from templates (use override if provided)
        system_prompt = system_prompt_override or default_summary_prompt()
        user_prompt = _user_template.render(query=query, results=top_results)

        logger.info(
            f"Generating AI summary for query: '{query}' using {len(top_results)} results"
        )

        # Log the prompts
        logger.info("=" * 80)
        logger.info("AI Summary Request")
        logger.info("=" * 80)
        logger.info("SYSTEM PROMPT:")
        logger.info(system_prompt)
        logger.info("-" * 80)
        logger.info("USER PROMPT:")
        logger.info(user_prompt)
        logger.info("=" * 80)

        # Get LLM instance
        llm = get_llm(model=model_key, temperature=temperature, max_tokens=max_tokens)

        # Use LangChain's ainvoke for async invocation with chat format
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
        usage_handler = UsageMetadataCallbackHandler()
        response = await llm.ainvoke(
            messages, config={"callbacks": [usage_handler]}  # type: ignore[arg-type]
        )

        # Return raw content, matching the streaming endpoint behaviour
        summary = message_text(response).strip()

        # Log the response
        logger.info("AI SUMMARY RESPONSE:")
        logger.info(summary)
        logger.info("=" * 80)

        logger.info(f"✓ Generated AI summary ({len(summary)} chars)")

        usage = summarize_usage_metadata(usage_handler, model_key)
        return summary, usage

    except Exception as e:
        logger.error(f"Error generating AI summary: {e}", exc_info=True)
        raise


_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z]*\n?")
_FENCE_CLOSE_RE = re.compile(r"\n?```$")
_LIST_PREFIX_RE = re.compile(r"^[\s\-\*•\d\.\)]+")


def _strip_code_fences(text: str) -> str:
    """Drop Markdown code fences the model may have wrapped the JSON in."""
    if text.startswith("```"):
        text = _FENCE_OPEN_RE.sub("", text)
        text = _FENCE_CLOSE_RE.sub("", text).strip()
    return text


def _extract_json_object(text: str) -> Any:
    """Best-effort parse of the first ``{...}`` object in ``text``, else None."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return None


def _clean_heading(value: Any) -> tuple[str, int]:
    """Normalise one heading entry (dict or str) to ``(title, level)``."""
    if isinstance(value, dict):
        raw_title = value.get("title") or ""
        level = 2 if value.get("level") == 2 else 1
    else:
        raw_title = str(value)
        level = 1
    return raw_title.strip()[:120], level


def _headings_from_obj(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build the heading list from a parsed ``{"headings": [...]}`` object."""
    headings: List[Dict[str, Any]] = []
    for h in obj.get("headings") or []:
        clean, level = _clean_heading(h)
        if clean:
            headings.append({"title": clean, "level": level})
    return headings


def _headings_from_lines(text: str) -> List[Dict[str, Any]]:
    """Fallback: treat each non-empty (de-bulleted) line as a level-1 heading."""
    headings: List[Dict[str, Any]] = []
    for line in text.splitlines():
        clean = _LIST_PREFIX_RE.sub("", line).strip()
        if clean and len(clean) <= 120:
            headings.append({"title": clean, "level": 1})
    return headings


def parse_brief_outline(
    raw: str, fallback_title: str = "Evidence Brief"
) -> tuple[str, List[Dict[str, Any]]]:
    """Parse an LLM outline response into ``(title, headings)``.

    Tolerant of code fences and stray prose around the JSON object. Each
    heading is normalised to ``{"title": str, "level": 1 | 2}``. Falls back to
    parsing a numbered/bulleted list, then to a single-section outline, so the
    caller always receives at least one heading with a level-1 first item.
    """
    text = _strip_code_fences((raw or "").strip())
    obj = _extract_json_object(text)

    title = (fallback_title or "Evidence Brief").strip() or "Evidence Brief"
    headings: List[Dict[str, Any]] = []
    if isinstance(obj, dict):
        if isinstance(obj.get("title"), str) and obj["title"].strip():
            title = obj["title"].strip()
        headings = _headings_from_obj(obj)

    # No JSON object at all — line-parse the prose. (A parsed-but-empty object
    # uses the Overview fallback below instead of line-parsing.)
    if not headings and not isinstance(obj, dict):
        headings = _headings_from_lines(text)

    if not headings:
        headings = [{"title": "Overview", "level": 1}]
    headings[0]["level"] = 1  # first item is always a top-level section
    return title, headings[:24]


async def generate_brief_outline(
    question: str,
    model_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    sources: Optional[List[Dict[str, Any]]] = None,
    instructions: str | None = None,
    num_headings: int | None = None,
) -> tuple[str, List[Dict[str, Any]], Dict[str, Any]]:
    """Generate research-brief section headings for a topic.

    ``question`` is the brief topic. ``instructions`` is optional author
    guidance, ``num_headings`` the desired number of top-level sections, and
    ``sources`` an optional sample of the most relevant document-library
    material (``{title, organization, year, snippet}``) so the headings are
    grounded in the themes actually present in the library. Prompts live in
    ``prompts/brief_outline_*.j2``.

    Returns ``(title, headings, usage)``; ``title`` falls back to the topic
    when the model does not supply one (callers typically force the title to
    the topic). Each heading is ``{"title": str, "level": 1 | 2}``; ``usage``
    is the token-usage payload from ``summarize_usage_metadata``.
    """
    system_prompt = _brief_outline_system_template.render()
    user_prompt = _brief_outline_user_template.render(
        topic=question.strip(),
        instructions=(instructions or "").strip() or None,
        num_headings=num_headings or 6,
        sources=sources or [],
    )
    llm = get_llm(
        model=model_key,
        temperature=temperature if temperature is not None else 0.2,
        max_tokens=max_tokens or 700,
    )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    usage_handler = UsageMetadataCallbackHandler()
    response = await llm.ainvoke(
        messages, config={"callbacks": [usage_handler]}  # type: ignore[arg-type]
    )
    raw = message_text(response).strip()
    logger.info("Brief outline raw response (%d chars): %s", len(raw), raw[:500])
    title, headings = parse_brief_outline(raw, fallback_title=question.strip())
    return title, headings, summarize_usage_metadata(usage_handler, model_key)


def _strip_section_wrapper(text: str) -> str:
    """Drop an accidental ```markdown fence or matching triple-quote wrapper the
    model sometimes adds around the returned section."""
    t = text.strip()
    if t.startswith("```"):
        # Remove leading ```lang line and a trailing ``` if present.
        lines = t.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    if t.startswith('"""') and t.endswith('"""') and len(t) >= 6:
        t = t[3:-3].strip()
    return t


async def revise_brief_section(
    content: str,
    instruction: str,
    model_key: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    voice_instructions: str | None = None,
    introduces_sub_sections: List[str] | None = None,
    writing_guide: str | None = None,
    document_instructions: str | None = None,
    section_instructions: str | None = None,
    target_words: int | None = None,
) -> tuple[str, Dict[str, Any]]:
    """Surgically revise one brief section's markdown per an instruction.

    ``introduces_sub_sections`` marks the section as a top-level heading's
    introduction to those sub-sections, so the revision keeps it one.

    A single LLM call — NOT deep research — so the existing wording and inline
    ``[n]`` citation markers are preserved and only the smallest necessary
    changes are made. Returns ``(revised_markdown, usage)`` where ``usage`` is
    the token-usage payload from ``summarize_usage_metadata``.
    Prompts live in ``prompts/brief_revise_*.j2``.
    """
    # The shared prompt Jinja env autoescapes (Bandit requires it), but these
    # templates emit a plain-text LLM prompt, not HTML — escaping would turn
    # quotes into entities (&#34;) that the model then echoes back into the
    # revised section verbatim. The user template disables autoescape in-place
    # ({% autoescape false %}), so pass the values as plain strings; unescape
    # entities already baked into stored content by renders predating this fix.
    from ui.backend.services.brief_section_prompt import brief_section_prompt_default

    system_prompt = _brief_revise_system_template.render()
    user_prompt = _brief_revise_user_template.render(
        writing_guide=writing_guide or brief_section_prompt_default(),
        document_instructions=document_instructions,
        section_instructions=section_instructions,
        target_words=target_words,
        instruction=html.unescape(instruction.strip()),
        content=html.unescape(content),
        voice_instructions=(
            html.unescape(voice_instructions.strip()) if voice_instructions else None
        ),
        intro_sub_sections=[html.unescape(s) for s in introduces_sub_sections or []],
    )
    llm = get_llm(
        model=model_key,
        temperature=temperature if temperature is not None else 0.2,
        max_tokens=max_tokens or 3000,
    )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    usage_handler = UsageMetadataCallbackHandler()
    response = await llm.ainvoke(
        messages, config={"callbacks": [usage_handler]}  # type: ignore[arg-type]
    )
    # Some models HTML-escape quotes/ampersands in their output (e.g. &#34;),
    # which would render literally in the section. Decode entities back to plain
    # text so the stored markdown is clean.
    revised = html.unescape(_strip_section_wrapper(message_text(response)))
    return revised, summarize_usage_metadata(usage_handler, model_key)
