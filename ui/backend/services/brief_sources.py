"""A brief's sources: the search filters every section's research is limited to.

A brief keeps them in its content under :data:`SOURCE_FILTERS_KEY`, keyed by the
data source's own filter field names (the keys Search uses), so a filter field
added to ``config.json`` works in briefs with no code change::

    {"version": 1,
     "values": {"country": ["Benin"], "published_year": ["2022", "2023"]},
     "ranges": {"src_budget_usd": {"min": 1000000, "max": null}}}

Values are lists, never comma-joined text. Ranges are only for the numeric
fields Search shows as ranges. The server applies them: research prepares them
once with the same step ``/search`` uses (``filter_resolution``) and passes them
to every search the brief makes.

When the configuration changes, :func:`check_source_filters` reports each saved
field that is no longer a filter; research refuses to run until it is removed,
so the evidence never widens silently.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from pipeline.db import get_default_filter_fields, get_taxonomy_filter_fields

SOURCE_FILTERS_KEY = "sourceFilters"
SOURCE_FILTERS_VERSION = 1
MAX_FIELDS = 20
MAX_VALUES = 200
MAX_VALUE_CHARS = 200
MAX_KEY_CHARS = 64
# The free-text title search matches words, not values, so it is not offered
# as a source for a whole brief.
EXCLUDED_FIELDS = frozenset({"title"})


class SourceRange(BaseModel):
    """One numeric range: either bound may be left open."""

    model_config = ConfigDict(extra="forbid")
    min: Optional[float] = None
    max: Optional[float] = None

    @model_validator(mode="after")
    def _bounds(self) -> "SourceRange":
        if self.min is None and self.max is None:
            raise ValueError("a range needs a minimum, a maximum or both")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("a range's minimum is above its maximum")
        return self


class SourceFilters(BaseModel):
    """The saved shape of a brief's sources."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(SOURCE_FILTERS_VERSION)
    values: Dict[str, List[str]] = Field(default_factory=dict)
    ranges: Dict[str, SourceRange] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _limits(self) -> "SourceFilters":
        if self.version != SOURCE_FILTERS_VERSION:
            raise ValueError(f"unknown sources version {self.version}")
        keys = list(self.values) + list(self.ranges)
        if len(keys) > MAX_FIELDS:
            raise ValueError(f"at most {MAX_FIELDS} filter fields")
        if set(self.values) & set(self.ranges):
            raise ValueError("a field is either a list of values or a range")
        for key in keys:
            if (
                not key
                or len(key) > MAX_KEY_CHARS
                or not key.replace("_", "").isalnum()
            ):
                raise ValueError(f"not a filter field name: {key!r}")
        for key, values in self.values.items():
            if not values:
                raise ValueError(f"{key}: choose at least one value")
            if len(values) > MAX_VALUES:
                raise ValueError(f"{key}: at most {MAX_VALUES} values")
            if any(not v.strip() or len(v) > MAX_VALUE_CHARS for v in values):
                raise ValueError(
                    f"{key}: values must be 1 to {MAX_VALUE_CHARS} characters"
                )
        return self

    def fields(self) -> FrozenSet[str]:
        return frozenset(self.values) | frozenset(self.ranges)

    def is_empty(self) -> bool:
        return not self.values and not self.ranges


@dataclass(frozen=True)
class SourceFiltersCheck:
    """What a brief's sources mean in the current configuration."""

    labels: List[str] = field(default_factory=list)
    # One per field this library no longer has: {"field": key, "message": text}.
    problems: List[Dict[str, str]] = field(default_factory=list)

    def messages(self) -> str:
        return " ".join(problem["message"] for problem in self.problems)


def source_fields(data_source: str) -> Dict[str, str]:
    """Filter fields a brief can use, key -> label, from the data source's config."""
    fields = {
        **get_default_filter_fields(data_source),
        **get_taxonomy_filter_fields(data_source),
    }
    return {k: v for k, v in fields.items() if k not in EXCLUDED_FIELDS}


def parse_source_filters(raw: Any) -> Optional[SourceFilters]:
    """The saved sources, or None when the brief has none.

    Raises ``ValueError`` with a readable reason when the shape is wrong.
    """
    if raw is None:
        return None
    try:
        parsed = SourceFilters.model_validate(raw)
    except ValidationError as exc:
        reasons = "; ".join(
            err["msg"].removeprefix("Value error, ") for err in exc.errors()
        )
        raise ValueError(f"Sources are not valid: {reasons}") from exc
    return None if parsed.is_empty() else parsed


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _runs(values: List[str]) -> List[str]:
    """Show consecutive whole numbers as one span: 2022, 2023, 2024 -> 2022–2024."""
    if len(values) < 3 or not all(v.strip().lstrip("-").isdigit() for v in values):
        return values
    numbers = sorted(int(v) for v in values)
    if numbers[-1] - numbers[0] != len(numbers) - 1:
        return values
    return [f"{numbers[0]}–{numbers[-1]}"]


def _range_text(bounds: SourceRange) -> str:
    low, high = bounds.min, bounds.max
    if low is not None and high is not None:
        return f"{_number(low)}–{_number(high)}"
    if low is not None:
        return f"{_number(low)} or more"
    if high is not None:
        return f"up to {_number(high)}"
    raise ValueError("a range needs a minimum, a maximum or both")


def _missing(name: str) -> str:
    return f'"{name}" is no longer a filter in this library. Remove it, or pick another field.'


def check_source_filters(
    filters: Optional[SourceFilters], data_source: str
) -> SourceFiltersCheck:
    """Labels for display, and the saved fields this library no longer has."""
    if filters is None:
        return SourceFiltersCheck()
    known = source_fields(data_source)
    labels: List[str] = []
    problems: List[Dict[str, str]] = []
    for key, values in filters.values.items():
        if key not in known:
            problems.append({"field": key, "message": _missing(key)})
            labels.append(f"{key}: {', '.join(values)}")
            continue
        labels.append(f"{known[key]}: {', '.join(_runs(values))}")
    for key, bounds in filters.ranges.items():
        if key not in known:
            problems.append({"field": key, "message": _missing(key)})
        labels.append(f"{known.get(key, key)}: {_range_text(bounds)}")
    return SourceFiltersCheck(labels=labels, problems=problems)


def validate_saved_source_filters(
    new_raw: Any, previous_raw: Any, data_source: str
) -> None:
    """Refuse a save whose sources are malformed or add a field the library lacks.

    A field the brief already had may stay while the user fixes it, so a brief
    with a filter the configuration has since dropped can still be edited.
    """
    try:
        new = parse_source_filters(new_raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if new is None:
        return
    try:
        previous = parse_source_filters(previous_raw)
    except ValueError:
        previous = None
    kept = previous.fields() if previous else frozenset()
    known = source_fields(data_source)
    added_unknown = sorted(f for f in new.fields() - kept if f not in known)
    if added_unknown:
        raise HTTPException(
            status_code=422,
            detail="This library has no filter called "
            + ", ".join(f'"{f}"' for f in added_unknown)
            + ".",
        )


def sections_with_other_sources(
    content: Dict[str, Any], labels: List[str]
) -> List[str]:
    """Sections whose current text was written with other sources than ``labels``.

    A run records the labels of the sources it was written with; a run without
    them was written over the whole library, as every run before this feature.
    """
    wanted = sorted(labels)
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
        if run is not None and sorted(run.get("sourceFilters") or []) != wanted:
            result.append(section["id"])
    return result


class SourceFiltersProblem(Exception):
    """Research can't run with these sources; the message says why."""


@dataclass(frozen=True)
class PreparedSourceFilters:
    """Sources ready for the chunk search: the filters, the fields the user
    chose (so query-driven narrowing leaves them alone), and their labels."""

    filters: Dict[str, Any]
    fields: FrozenSet[str]
    labels: Tuple[str, ...]


def search_filters(filters: SourceFilters) -> Dict[str, Any]:
    """The search's own filter form: lists, and ``<field>_min/_max`` bounds."""
    result: Dict[str, Any] = {
        key: list(values) for key, values in filters.values.items()
    }
    for key, bounds in filters.ranges.items():
        if bounds.min is not None:
            result[f"{key}_min"] = bounds.min
        if bounds.max is not None:
            result[f"{key}_max"] = bounds.max
    return result


def numeric_range_fields(data_source: str, db, pg, keys: List[str]) -> FrozenSet[str]:
    """Which of ``keys`` the facets treat as numeric ranges, as Search shows them."""
    from pipeline.db import get_src_field_mapping
    from ui.backend.utils.facet_helpers import build_facets_from_db
    from ui.backend.utils.filter_helpers import resolve_storage_field

    known = source_fields(data_source)
    _, ranges = build_facets_from_db(
        db,
        {key: known[key] for key in keys},
        None,
        resolve_storage_field,
        pg=pg,
        src_field_mapping=get_src_field_mapping(data_source),
    )
    return frozenset(ranges)


def prepare_source_filters(
    filters: Optional[SourceFilters], data_source: str, db, pg
) -> Optional[PreparedSourceFilters]:
    """Check and resolve sources once for a research run (blocking: call it
    through ``run_in_threadpool``). Raises :class:`SourceFiltersProblem`."""
    if filters is None:
        return None
    check = check_source_filters(filters, data_source)
    if check.problems:
        raise SourceFiltersProblem(check.messages())
    if filters.ranges:
        numeric = numeric_range_fields(data_source, db, pg, sorted(filters.ranges))
        for key in sorted(set(filters.ranges) - numeric):
            label = source_fields(data_source).get(key, key)
            raise SourceFiltersProblem(
                f'"{label}" no longer holds numbers in this library, so it can\'t '
                "take a range. Pick values instead."
            )
    from ui.backend.services.filter_resolution import resolve_chunk_search_filters

    prepared = search_filters(filters)
    resolve_chunk_search_filters(prepared, db, pg, data_source)
    return PreparedSourceFilters(
        filters=prepared, fields=filters.fields(), labels=tuple(check.labels)
    )
