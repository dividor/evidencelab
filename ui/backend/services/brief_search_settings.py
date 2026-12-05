"""A brief's search and content settings: how every section's research searches.

They are the Search page's settings that change what research finds (search
mode, keyword boost, reranker, recency boost, field boosts, wide search,
minimum chunk size and section types), saved in the brief's content under
:data:`SEARCH_SETTINGS_KEY` with the keys the Search page and Group Settings
use::

    {"version": 1, "rerank": false, "sectionTypes": ["findings"], ...}

A key the brief doesn't hold takes the brief owner's group default, the value
the Search page starts from (:func:`group_defaults`). So a brief saved before a
setting existed, or with no settings at all, researches with those defaults,
and the page that shows the brief and the research that runs it agree.

The settings that only change the Search page's display or its AI Summary
(semantic highlighting, minimum score, deduplication, grouping by document)
are not here: research doesn't use them.
"""

from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pipeline.processors.tagging.tagger_constants import SECTION_TYPES
from ui.backend.services.brief_sources import source_fields
from ui.backend.services.search_defaults import (
    SYSTEM_SEARCH_DEFAULTS,
    default_section_types,
)

SEARCH_SETTINGS_KEY = "searchSettings"
SEARCH_SETTINGS_VERSION = 1
MAX_BOOST_FIELDS = 10
MAX_KEY_CHARS = 64

# The saved key, as the Search page and Group Settings name it, and the
# SYSTEM_SEARCH_DEFAULTS key of its default.
_SYSTEM_DEFAULT_KEYS = {
    "denseWeight": "dense_weight",
    "keywordBoostShortQueries": "keyword_boost_short_queries",
    "rerank": "rerank",
    "recencyBoost": "recency_boost",
    "recencyWeight": "recency_weight",
    "recencyScaleDays": "recency_scale_days",
    "fieldBoost": "field_boost",
    "wideSearch": "wide_search",
    "wideGroupSize": "wide_group_size",
    "wideLimit": "wide_limit",
    "minChunkSize": "min_chunk_size",
}
SETTING_KEYS = (*_SYSTEM_DEFAULT_KEYS, "fieldBoostFields", "sectionTypes")


class BriefSearchSettings(BaseModel):
    """The saved shape. Every setting may be left out: it then takes the group
    default. The bounds are wider than the Search page's controls, which stay
    inside them."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(SEARCH_SETTINGS_VERSION)
    denseWeight: Optional[float] = Field(None, ge=0, le=1)
    keywordBoostShortQueries: Optional[bool] = None
    rerank: Optional[bool] = None
    recencyBoost: Optional[bool] = None
    recencyWeight: Optional[float] = Field(None, ge=0, le=1)
    recencyScaleDays: Optional[int] = Field(None, ge=1, le=3650)
    fieldBoost: Optional[bool] = None
    fieldBoostFields: Optional[Dict[str, float]] = None
    wideSearch: Optional[bool] = None
    wideGroupSize: Optional[int] = Field(None, ge=1, le=50)
    wideLimit: Optional[int] = Field(None, ge=1, le=200)
    minChunkSize: Optional[int] = Field(None, ge=0, le=5000)
    sectionTypes: Optional[List[str]] = None

    @field_validator("version")
    @classmethod
    def _version(cls, v: int) -> int:
        if v != SEARCH_SETTINGS_VERSION:
            raise ValueError(f"unknown settings version {v}")
        return v

    @field_validator("fieldBoostFields")
    @classmethod
    def _boost_fields(cls, v: Optional[Dict[str, float]]) -> Optional[Dict[str, float]]:
        if v is None:
            return v
        if len(v) > MAX_BOOST_FIELDS:
            raise ValueError(f"at most {MAX_BOOST_FIELDS} boosted fields")
        for key, weight in v.items():
            if (
                not key
                or len(key) > MAX_KEY_CHARS
                or not key.replace("_", "").isalnum()
            ):
                raise ValueError(f"not a field name: {key!r}")
            if not 0 < weight <= 5:
                raise ValueError(f"{key}: a boost weight is above 0 and at most 5")
        return v

    @field_validator("sectionTypes")
    @classmethod
    def _sections(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        unknown = sorted(set(v) - set(SECTION_TYPES))
        if unknown:
            raise ValueError("not a section type: " + ", ".join(unknown))
        return [s for s in SECTION_TYPES if s in v]


def parse_search_settings(raw: Any) -> Optional[BriefSearchSettings]:
    """The saved settings, or None when the brief has none.

    Raises ``ValueError`` with a readable reason when the shape is wrong.
    """
    if raw is None:
        return None
    try:
        return BriefSearchSettings.model_validate(raw)
    except ValidationError as exc:
        reasons = "; ".join(
            err["msg"].removeprefix("Value error, ") for err in exc.errors()
        )
        raise ValueError(f"Search settings are not valid: {reasons}") from exc


def validate_saved_search_settings(raw: Any) -> None:
    """Refuse a save whose settings are malformed or out of range (422)."""
    try:
        parse_search_settings(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _boost_fields_from(value: Any) -> Optional[Dict[str, float]]:
    """Field boosts as a dict; groups and the system default may store them as
    ``"country:1,organization:0.5"``."""
    if isinstance(value, dict):
        return {str(k): float(w) for k, w in value.items()}
    if isinstance(value, str) and value.strip():
        pairs = (part.split(":", 1) for part in value.split(",") if ":" in part)
        return {k.strip(): float(w) for k, w in pairs}
    return None


def _sections_from(value: Any) -> Optional[List[str]]:
    if isinstance(value, list):
        return [str(s).strip().lower() for s in value if str(s).strip()]
    if isinstance(value, str):
        return [s.strip().lower() for s in value.split(",") if s.strip()]
    return None


def group_defaults(group_settings: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Every setting as the Search page starts it for a member of these groups:
    the system default, then the group's override (``user_effective_settings``)."""
    defaults: Dict[str, Any] = {
        key: SYSTEM_SEARCH_DEFAULTS[system_key]
        for key, system_key in _SYSTEM_DEFAULT_KEYS.items()
    }
    defaults["fieldBoostFields"] = _boost_fields_from(
        SYSTEM_SEARCH_DEFAULTS["field_boost_fields"]
    )
    defaults["sectionTypes"] = _sections_from(default_section_types())
    groups = group_settings or {}
    overrides: Dict[str, Any] = {
        key: groups[key] for key in _SYSTEM_DEFAULT_KEYS if groups.get(key) is not None
    }
    boosts = _boost_fields_from(groups.get("fieldBoostFields"))
    if boosts is not None:
        overrides["fieldBoostFields"] = boosts
    sections = _sections_from(groups.get("sectionTypes"))
    if sections is not None:
        overrides["sectionTypes"] = sections
    defaults.update(overrides)
    return _complete(defaults)


def _complete(values: Dict[str, Any]) -> Dict[str, Any]:
    """All settings, checked and in their canonical form (no ``version``)."""
    checked = BriefSearchSettings.model_validate(values)
    return checked.model_dump(exclude={"version"})


def effective_settings(
    saved: Optional[BriefSearchSettings], defaults: Dict[str, Any]
) -> Dict[str, Any]:
    """What research uses: the brief's saved settings over the group defaults."""
    chosen = saved.model_dump(exclude={"version"}, exclude_none=True) if saved else {}
    return _complete({**defaults, **chosen})


def search_kwargs(settings: Dict[str, Any]) -> Dict[str, Any]:
    """The research search's keyword arguments (``assistant_graph`` names)."""
    return {
        "dense_weight": settings["denseWeight"],
        "keyword_boost_short_queries": settings["keywordBoostShortQueries"],
        "recency_boost": settings["recencyBoost"],
        "recency_weight": settings["recencyWeight"],
        "recency_scale_days": settings["recencyScaleDays"],
        "field_boost_enabled": settings["fieldBoost"],
        "field_boost_fields": settings["fieldBoostFields"] or {},
        "wide_search": settings["wideSearch"],
        "wide_group_size": settings["wideGroupSize"],
        "wide_limit": settings["wideLimit"],
        "min_chunk_size": settings["minChunkSize"],
        "section_types": settings["sectionTypes"] or [],
    }


def _on_off(value: bool) -> str:
    return "on" if value else "off"


def _number(value: float) -> str:
    return f"{value:g}"


def _period(days: int) -> str:
    if days % 365 == 0:
        years = days // 365
        return "1 year" if years == 1 else f"{years} years"
    if days % 30 == 0:
        months = days // 30
        return "1 month" if months == 1 else f"{months} months"
    return f"{days} days"


def _section_label(key: str) -> str:
    return key.replace("_", " ").title()


def _search_labels(
    s: Dict[str, Any], d: Dict[str, Any], fields: Dict[str, str]
) -> List[str]:
    labels: List[str] = []
    if s["denseWeight"] != d["denseWeight"]:
        labels.append(f"Search Mode: {round(s['denseWeight'] * 100)}% semantic")
    if s["keywordBoostShortQueries"] != d["keywordBoostShortQueries"]:
        labels.append(
            f"Keyword Boost Short Queries: {_on_off(s['keywordBoostShortQueries'])}"
        )
    if s["rerank"] != d["rerank"]:
        labels.append(f"Reranker: {_on_off(s['rerank'])}")
    recency = ("recencyBoost", "recencyWeight", "recencyScaleDays")
    if any(s[k] != d[k] for k in recency):
        labels.append(
            "Boost Recent Reports: "
            + (
                f"weight {_number(s['recencyWeight'])}, "
                f"over {_period(s['recencyScaleDays'])}"
                if s["recencyBoost"]
                else "off"
            )
        )
    boosts = s["fieldBoostFields"] or {}
    if s["fieldBoost"] != d["fieldBoost"] or (
        s["fieldBoost"] and boosts != (d["fieldBoostFields"] or {})
    ):
        detail = ", ".join(
            f"{fields.get(k, _section_label(k))} {_number(w)}"
            for k, w in boosts.items()
        )
        on = s["fieldBoost"] and detail
        labels.append(f"Field Level Boosting: {detail if on else 'off'}")
    wide = ("wideSearch", "wideGroupSize", "wideLimit")
    if any(s[k] != d[k] for k in wide):
        labels.append(
            "Wide Search: "
            + (
                f"{s['wideLimit']} documents, up to {s['wideGroupSize']} results each"
                if s["wideSearch"]
                else "off"
            )
        )
    return labels


def setting_labels(
    settings: Dict[str, Any], defaults: Dict[str, Any], data_source: str
) -> List[str]:
    """The settings that differ from the group defaults, in plain words, with
    the names the Search page uses. Settings left at the default aren't listed."""
    labels = _search_labels(settings, defaults, source_fields(data_source))
    if settings["minChunkSize"] != defaults["minChunkSize"]:
        labels.append(f"Min Chunk Size: {settings['minChunkSize']} characters")
    if set(settings["sectionTypes"] or []) != set(defaults["sectionTypes"] or []):
        chosen = settings["sectionTypes"] or []
        labels.append(
            "Sections: "
            + (", ".join(_section_label(s) for s in chosen) if chosen else "all")
        )
    return labels


def sections_with_other_settings(
    content: Dict[str, Any], settings: Dict[str, Any]
) -> List[str]:
    """Sections whose current text was written with other settings than these.

    A run records the settings it used. A run without them was written before
    briefs had settings, when nothing recorded them, so it isn't flagged.
    """
    result: List[str] = []
    for section in content.get("sections") or []:
        current = section.get("currentRunId")
        run = next(
            (
                r
                for r in section.get("runs") or []
                if current and r.get("id") == current
            ),
            None,
        )
        used = (run or {}).get(SEARCH_SETTINGS_KEY)
        if used is None:
            continue
        try:
            same = _complete(used) == settings
        except ValidationError:
            same = False
        if not same:
            result.append(section["id"])
    return result
