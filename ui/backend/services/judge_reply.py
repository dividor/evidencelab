"""How long a judge's answer may be, and the JSON object read from it."""

import json

# How long a judge's answer may be when config.json does not say
# (application.judge.max_tokens). An answer stops as soon as it is complete, so
# the limit only matters for a judge that writes at length.
JUDGE_MAX_TOKENS_DEFAULT = 4000


def judge_max_tokens() -> int:
    """The most output tokens one judge answer may use: ``application.judge.max_tokens``.

    A judge that writes more than the limit has its JSON answer cut off, and the
    check then records an error for that part. Claude Haiku 4.5 needed more than
    the 900 tokens the section checks used to allow.
    """
    from pipeline.db import get_application_config

    value = (get_application_config().get("judge") or {}).get(
        "max_tokens", JUDGE_MAX_TOKENS_DEFAULT
    )
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("application.judge.max_tokens must be a positive integer")
    return value


def leading_json(text: str) -> str:
    """The first JSON object in a judge's answer, without words around it.

    Some judges add a sentence before or after the object. The object is what
    the check reads, and its schema still validates it. An answer with no
    readable object is returned as it is, so its parser reports the problem.
    """
    start = text.find("{")
    if start == -1:
        return text
    try:
        _value, end = json.JSONDecoder().raw_decode(text, start)
    except ValueError:
        return text
    return text[start:end]
