"""Pydantic schemas for user authentication and permissions."""

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastapi_users import schemas
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    computed_field,
    field_validator,
    model_validator,
)

# ---------------------------------------------------------------------------
# JSONB safety helpers
# ---------------------------------------------------------------------------

_MAX_JSONB_DEPTH = 10
# Cap on JSONB-bound payloads when serialised (≈1 MB; under the 2 MB request-body cap).
_MAX_JSONB_SIZE = 1_000_000


def _check_jsonb_depth(
    obj: Any, depth: int = 0, max_depth: int = _MAX_JSONB_DEPTH
) -> None:
    """Raise ValueError when *obj* exceeds the allowed nesting depth."""
    if depth > max_depth:
        raise ValueError(f"JSONB nesting exceeds maximum depth of {max_depth}")
    if isinstance(obj, dict):
        for v in obj.values():
            _check_jsonb_depth(v, depth + 1, max_depth)
    elif isinstance(obj, list):
        for item in obj:
            _check_jsonb_depth(item, depth + 1, max_depth)


def _validate_jsonb(v: Any) -> Any:
    """Validate a JSONB-bound value for depth and approximate size."""
    if v is None:
        return v
    _check_jsonb_depth(v)
    import json

    if len(json.dumps(v, default=str)) > _MAX_JSONB_SIZE:
        raise ValueError(
            f"JSONB payload exceeds maximum size of {_MAX_JSONB_SIZE} characters"
        )
    return v


# Values anonymous visitors can store (ratings, activity) are later shown to
# administrators. Two kinds are refused because a browser could run them: a
# data: URL that is not a raster image (it is shown as an image, and an SVG can
# carry script), and a javascript: or vbscript: value in a link field (url,
# link, href, *_url), which the admin screens render as a link. Other text is
# shown as text, so it is left alone. Browsers ignore whitespace and control
# characters inside a scheme, so those are removed before the check.
_RASTER_DATA_URL = re.compile(
    r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=\s]*$", re.IGNORECASE
)
_SCHEME_NOISE = re.compile(r"[\x00-\x20\x7f]+")
_EXECUTABLE_SCHEMES = ("javascript:", "vbscript:")


def _is_link_field(key: Optional[str]) -> bool:
    return key is not None and (key in ("url", "link", "href") or key.endswith("_url"))


def _check_not_executable(value: str, is_link: bool) -> None:
    compact = _SCHEME_NOISE.sub("", value).lower()
    if compact.startswith("data:") and not _RASTER_DATA_URL.match(value.strip()):
        raise ValueError("Only PNG, JPEG, WebP or GIF data URLs are accepted")
    if is_link and compact.startswith(_EXECUTABLE_SCHEMES):
        raise ValueError("Script URLs are not accepted in link fields")


def _reject_executable_values(obj: Any, key: Optional[str] = None) -> Any:
    """Raise ValueError if *obj* holds a value a browser would run (see above)."""
    if isinstance(obj, str):
        _check_not_executable(obj, _is_link_field(key))
    elif isinstance(obj, dict):
        for item_key, item in obj.items():
            _reject_executable_values(item, str(item_key))
    elif isinstance(obj, list):
        for item in obj:
            _reject_executable_values(item, key)
    return obj


def _validate_untrusted_jsonb(v: Any) -> Any:
    """Validate a JSONB value an anonymous visitor may have sent."""
    return _reject_executable_values(_validate_jsonb(v))


# ---------------------------------------------------------------------------
# fastapi-users schemas (registration, login, profile)
# ---------------------------------------------------------------------------


def _clean_name_field(v: Optional[str]) -> Optional[str]:
    """Strip whitespace from name fields; treat blank as None."""
    if v is not None:
        v = v.strip()
        if len(v) == 0:
            return None
    return v


class UserRead(schemas.BaseUser[uuid.UUID]):
    """Public user representation returned by read endpoints."""

    first_name: Optional[str] = None
    last_name: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @computed_field  # type: ignore[misc]
    @property
    def display_name(self) -> Optional[str]:
        """Backward-compatible computed full name."""
        parts = [p for p in (self.first_name, self.last_name) if p]
        return " ".join(parts) if parts else None


class UserCreate(schemas.BaseUserCreate):
    """Fields accepted when registering a new user."""

    first_name: Optional[str] = Field(None, max_length=255)
    last_name: Optional[str] = Field(None, max_length=255)

    @field_validator("first_name", "last_name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        return _clean_name_field(v)


class AdminUserCreate(BaseModel):
    """Payload for admin-initiated user creation (no email verification)."""

    email: str = Field(..., max_length=320)
    password: str = Field(..., max_length=128)
    first_name: Optional[str] = Field(None, max_length=255)
    last_name: Optional[str] = Field(None, max_length=255)

    @field_validator("first_name", "last_name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        return _clean_name_field(v)


EMAIL_NOT_CHANGEABLE = (
    "The email address can't be changed: it is the address the account signs "
    "in with."
)
PASSWORD_NOT_CHANGEABLE = (
    "The password can't be changed here. Use 'Forgot password' on the sign-in "
    "screen, which sends a link to the account's email address."
)


class UserUpdate(schemas.BaseUserUpdate):
    """Fields accepted by PATCH /users/me and /users/{id}: the person's name.

    The email address and password are refused. Changing them needed only a
    session, so whoever held one could take the account over, and a new address
    was never checked against AUTH_ALLOWED_EMAIL_DOMAINS or proved to belong
    to the person. Passwords change through the emailed reset link.
    """

    first_name: Optional[str] = Field(None, max_length=255)
    last_name: Optional[str] = Field(None, max_length=255)

    @field_validator("first_name", "last_name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        return _clean_name_field(v)

    @field_validator("email")
    @classmethod
    def refuse_email(cls, v: Optional[str]) -> None:
        if v is not None:
            raise ValueError(EMAIL_NOT_CHANGEABLE)
        return None

    @field_validator("password")
    @classmethod
    def refuse_password(cls, v: Optional[str]) -> None:
        if v is not None:
            raise ValueError(PASSWORD_NOT_CHANGEABLE)
        return None


# ---------------------------------------------------------------------------
# Group & permission schemas
# ---------------------------------------------------------------------------


class GroupBase(BaseModel):
    """Shared group fields."""

    name: str
    description: Optional[str] = None


class GroupCreate(GroupBase):
    """Fields for creating a new group."""


class SearchSettings(BaseModel):
    """Per-group search/content setting overrides (partial — only set keys override)."""

    denseWeight: Optional[float] = None
    rerank: Optional[bool] = None
    recencyBoost: Optional[bool] = None
    recencyWeight: Optional[float] = None
    recencyScaleDays: Optional[int] = None
    sectionTypes: Optional[list[str]] = None
    keywordBoostShortQueries: Optional[bool] = None
    minChunkSize: Optional[int] = None
    semanticHighlighting: Optional[bool] = None
    autoMinScore: Optional[bool] = None
    deduplicate: Optional[bool] = None
    fieldBoost: Optional[bool] = None
    fieldBoostFields: Optional[dict[str, float]] = None
    greetingMessage: Optional[str] = None
    # Group Settings > LLMs: supported_llms keys that override config.json's
    # model for the search AI summary, Briefs and evaluation judging
    # (ui.backend.services.llm_choice).
    embeddingModel: Optional[str] = None
    summaryModel: Optional[str] = None
    briefModel: Optional[str] = None
    judgeModel: Optional[str] = None


class GroupUpdate(BaseModel):
    """Fields for updating an existing group."""

    name: Optional[str] = None
    description: Optional[str] = None
    search_settings: Optional[dict] = None
    summary_prompt: Optional[str] = None


class GroupRead(GroupBase):
    """Group representation returned by read endpoints."""

    id: uuid.UUID
    is_default: bool
    created_at: datetime
    datasource_keys: list[str] = []
    member_count: int = 0
    search_settings: Optional[dict] = None
    summary_prompt: Optional[str] = None

    model_config = {"from_attributes": True}


class GroupMemberAdd(BaseModel):
    """Payload for adding a user to a group."""

    user_id: uuid.UUID


class GroupDatasourceSet(BaseModel):
    """Payload for setting the datasource keys a group can access."""

    datasource_keys: list[str]


# ---------------------------------------------------------------------------
# Rating & activity schemas
# ---------------------------------------------------------------------------

VALID_RATING_TYPES = {
    "search_result",
    "ai_summary",
    "doc_summary",
    "taxonomy",
    "heatmap",
    "chat",
    "assistant-basic",
    "assistant-deep-research",
    # Free-form page feedback submitted via the floating feedback button.
    # Score is unused for this type; clients submit a sentinel value (3).
    "page_feedback",
}


class RatingCreate(BaseModel):
    """Payload for creating or updating a rating."""

    rating_type: str
    reference_id: str = Field(..., max_length=255)
    item_id: Optional[str] = Field(None, max_length=255)
    score: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=2000)
    context: Optional[dict] = None
    url: Optional[str] = Field(None, max_length=2000)

    @field_validator("rating_type")
    @classmethod
    def validate_rating_type(cls, v: str) -> str:
        if v not in VALID_RATING_TYPES:
            raise ValueError(
                f"rating_type must be one of: {', '.join(sorted(VALID_RATING_TYPES))}"
            )
        return v

    @field_validator("context")
    @classmethod
    def validate_context(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_untrusted_jsonb(v)

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: Optional[str]) -> Optional[str]:
        return _reject_executable_values(v, "url")


# ---------------------------------------------------------------------------
# Admin response (triage) statuses
# ---------------------------------------------------------------------------
# Stored as a plain VARCHAR(32) in the DB and validated here so new values
# can be added without a migration. Order matters: the frontend uses the
# first entry as the default selection for unfilled responses.
VALID_RESPONSE_STATUSES = (
    "open",
    "acknowledged",
    "info_needed",
    "resolved",
    "wontfix",
)


class RatingRead(BaseModel):
    """Rating representation returned by read endpoints."""

    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    user_email: Optional[str] = None
    user_display_name: Optional[str] = None
    rating_type: str
    reference_id: str
    item_id: Optional[str] = None
    score: int
    comment: Optional[str] = None
    context: Optional[dict] = None
    url: Optional[str] = None
    response_status: Optional[str] = None
    response_notes: Optional[str] = None
    responded_by_user_id: Optional[uuid.UUID] = None
    responded_by_email: Optional[str] = None
    responded_by_display_name: Optional[str] = None
    responded_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RatingResponseUpdate(BaseModel):
    """Payload for the admin response (triage) endpoint.

    Both fields are optional so callers can update status alone, notes
    alone, or both. Passing ``None`` for ``response_status`` clears the
    status (and audit fields).
    """

    response_status: Optional[str] = Field(None, max_length=32)
    response_notes: Optional[str] = Field(None, max_length=4000)

    @field_validator("response_status")
    @classmethod
    def validate_response_status(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in VALID_RESPONSE_STATUSES:
            raise ValueError(
                "response_status must be one of: " + ", ".join(VALID_RESPONSE_STATUSES)
            )
        return v


class _TokenUsageFields(BaseModel):
    """Optional LLM usage and cost fields shared by activity schemas.

    Defined once and mixed into the create/update/read schemas so the
    validation bounds stay consistent across endpoints.
    """

    llm_model: Optional[str] = Field(None, max_length=128)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    cost_usd: Optional[Decimal] = Field(None, ge=0, le=1000)


class ActivityCreate(_TokenUsageFields):
    """Payload for logging a search activity."""

    search_id: str = Field(..., max_length=100)
    query: str = Field(..., max_length=5000)
    filters: Optional[dict] = None
    search_results: Optional[list] = None
    ai_summary: Optional[str] = Field(None, max_length=100_000)
    url: Optional[str] = Field(None, max_length=2000)
    session_id: Optional[str] = Field(None, max_length=64)

    @field_validator("filters")
    @classmethod
    def validate_filters(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_untrusted_jsonb(v)

    @field_validator("search_results")
    @classmethod
    def validate_search_results(cls, v: Optional[list]) -> Optional[list]:
        return _validate_untrusted_jsonb(v)

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: Optional[str]) -> Optional[str]:
        return _reject_executable_values(v, "url")


class ActivitySummaryUpdate(_TokenUsageFields):
    """Payload for updating an existing activity record.

    All fields optional: send ai_summary to update the summary text,
    summary_duration_ms to record how long the summary took,
    drilldown_tree to capture the AI Summary Tree structure.
    """

    ai_summary: Optional[str] = Field(None, max_length=100_000)
    summary_duration_ms: Optional[float] = Field(None, ge=0, le=600_000)
    drilldown_tree: Optional[dict] = None

    @field_validator("drilldown_tree")
    @classmethod
    def validate_drilldown_tree(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_untrusted_jsonb(v)


class ActivitySummaryUpdateAnonymous(_TokenUsageFields):
    """Payload for updating an activity record (authenticated or anonymous)."""

    ai_summary: Optional[str] = Field(None, max_length=100_000)
    summary_duration_ms: Optional[float] = Field(None, ge=0, le=600_000)
    drilldown_tree: Optional[dict] = None
    session_id: Optional[str] = Field(None, max_length=64)

    @field_validator("drilldown_tree")
    @classmethod
    def validate_drilldown_tree(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_untrusted_jsonb(v)


class ActivityRead(_TokenUsageFields):
    """Activity representation returned by admin endpoints."""

    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    session_id: Optional[str] = None
    user_email: Optional[str] = None
    user_display_name: Optional[str] = None
    search_id: uuid.UUID
    query: str
    filters: Optional[dict] = None
    search_results: Optional[Any] = None
    ai_summary: Optional[str] = None
    url: Optional[str] = None
    has_ratings: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Saved research schemas
# ---------------------------------------------------------------------------

_MAX_RESEARCH_JSONB_SIZE = 10_000_000  # 10 MB limit for full research trees
_MAX_RESEARCH_JSONB_DEPTH = (
    20  # Research trees are deeply nested (nodes → results → headings)
)


def _validate_research_jsonb(v: Any) -> Any:
    """Validate a research JSONB payload (larger limit than standard)."""
    if v is None:
        return v
    _check_jsonb_depth(v, max_depth=_MAX_RESEARCH_JSONB_DEPTH)
    import json

    if len(json.dumps(v, default=str)) > _MAX_RESEARCH_JSONB_SIZE:
        raise ValueError(
            f"Research tree exceeds maximum size of "
            f"{_MAX_RESEARCH_JSONB_SIZE} characters"
        )
    return v


class SavedResearchCreate(BaseModel):
    """Payload for saving a research tree."""

    title: str = Field(..., max_length=500)
    query: str = Field(..., max_length=5000)
    filters: Optional[dict] = None
    data_source: Optional[str] = Field(None, max_length=255)
    drilldown_tree: dict

    @field_validator("filters")
    @classmethod
    def validate_filters(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_jsonb(v)

    @field_validator("drilldown_tree")
    @classmethod
    def validate_tree(cls, v: dict) -> dict:
        return _validate_research_jsonb(v)


class SavedResearchUpdate(BaseModel):
    """Payload for updating saved research."""

    title: Optional[str] = Field(None, max_length=500)
    drilldown_tree: Optional[dict] = None
    filters: Optional[dict] = None

    @field_validator("filters")
    @classmethod
    def validate_filters(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_jsonb(v)

    @field_validator("drilldown_tree")
    @classmethod
    def validate_tree(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_research_jsonb(v)


class SavedResearchRead(BaseModel):
    """Full saved research returned by read endpoints."""

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    query: str
    filters: Optional[dict] = None
    data_source: Optional[str] = None
    drilldown_tree: dict
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SavedResearchListItem(BaseModel):
    """Compact saved research for list/table views (omits large tree)."""

    id: uuid.UUID
    title: str
    query: str
    data_source: Optional[str] = None
    node_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Brief Central schemas (briefs, templates, voice profiles, shares)
# ---------------------------------------------------------------------------

# The longest research prompt an author can write: a brief's instructions, a
# section's guidance, an Edit or Update instruction, a template prompt. A length
# target has the same bounds as the assistant request that carries it.
BRIEF_PROMPT_MAX_CHARS = 5000
VOICE_INSTRUCTIONS_MAX_CHARS = 10_000
# A brief's topic is its question (``BriefCreate.query``); a section heading
# is a template heading's title.
BRIEF_TOPIC_MAX_CHARS = 5000
BRIEF_HEADING_MAX_CHARS = 500
BRIEF_MAX_SECTIONS = 100
TARGET_WORDS_MIN = 50
TARGET_WORDS_MAX = 5000


class VoiceProfileCreate(BaseModel):
    """Payload for creating a voice & tone profile."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    instructions: str = Field(
        ..., min_length=1, max_length=VOICE_INSTRUCTIONS_MAX_CHARS
    )


class VoiceProfileUpdate(BaseModel):
    """Payload for updating a voice & tone profile."""

    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    instructions: Optional[str] = Field(
        None, min_length=1, max_length=VOICE_INSTRUCTIONS_MAX_CHARS
    )


class VoiceProfileRead(BaseModel):
    """Voice & tone profile returned by read endpoints.

    ``can_edit`` is true for the owner; a profile shared with the reader is
    use-only. ``share_count`` is only filled in for the owner.
    """

    id: uuid.UUID
    name: str
    description: Optional[str] = None
    instructions: str
    owner_name: Optional[str] = None
    can_edit: bool = True
    share_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BriefTemplateHeading(BaseModel):
    """One heading in a brief template.

    ``prompt`` is the section's research instructions; ``voice_profile_id``
    and ``target_words`` override the brief defaults for that section. All
    three are optional, and absent means "use the brief default".
    """

    title: str = Field(..., min_length=1, max_length=BRIEF_HEADING_MAX_CHARS)
    sub: bool = False
    text: Optional[str] = Field(None, max_length=100_000)
    prompt: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    voice_profile_id: Optional[uuid.UUID] = None
    target_words: Optional[int] = Field(None, ge=TARGET_WORDS_MIN, le=TARGET_WORDS_MAX)


class BriefTemplateCreate(BaseModel):
    """Payload for creating a brief template."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    headings: List[BriefTemplateHeading] = Field(
        ..., min_length=1, max_length=BRIEF_MAX_SECTIONS
    )
    with_text: bool = False
    # Brief-wide defaults: research instructions for every section, the
    # default voice & tone profile and the default section length.
    prompt: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    voice_profile_id: Optional[uuid.UUID] = None
    target_words: Optional[int] = Field(None, ge=TARGET_WORDS_MIN, le=TARGET_WORDS_MAX)


class BriefTemplateUpdate(BaseModel):
    """Payload for updating a brief template.

    Omitted fields are left unchanged. ``prompt``, ``voice_profile_id`` and
    ``target_words`` may be sent as null to clear them.
    """

    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    headings: Optional[List[BriefTemplateHeading]] = Field(
        None, min_length=1, max_length=100
    )
    with_text: Optional[bool] = None
    prompt: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    voice_profile_id: Optional[uuid.UUID] = None
    target_words: Optional[int] = Field(None, ge=TARGET_WORDS_MIN, le=TARGET_WORDS_MAX)


class BriefTemplateRead(BaseModel):
    """Brief template returned by read endpoints.

    ``can_edit`` is true for the owner; a template shared with the reader is
    use-only. ``share_count`` is only filled in for the owner.
    """

    id: uuid.UUID
    name: str
    description: Optional[str] = None
    headings: List[BriefTemplateHeading]
    with_text: bool
    prompt: Optional[str] = None
    voice_profile_id: Optional[uuid.UUID] = None
    target_words: Optional[int] = None
    use_count: int
    owner_name: Optional[str] = None
    can_edit: bool = True
    share_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LibraryHeadingRead(BaseModel):
    """A template heading as a list card shows it: its number and title, and
    whether it has a prompt. The heading's text and prompt are left out."""

    num: str
    title: str
    sub: bool = False
    has_prompt: bool = False


class BriefTemplateAdminItem(BaseModel):
    """A template in the administrators' "All Templates" list.

    It holds what the card shows and nothing else: ``note`` is the line under
    the headings, ready to show ("6 headings · 2 prompts · used 4 times").
    """

    id: uuid.UUID
    name: str
    description: Optional[str] = None
    headings: List[LibraryHeadingRead]
    note: str
    owner_name: Optional[str] = None
    owner_email: Optional[str] = None
    share_count: int = 0
    created_at: datetime
    updated_at: datetime


class VoiceProfileAdminItem(BaseModel):
    """A voice & tone profile in the administrators' "All Voice & Tone" list.

    ``instructions_opening`` is the start of the style instructions, already
    cut to what the card shows.
    """

    id: uuid.UUID
    name: str
    description: Optional[str] = None
    instructions_opening: str
    owner_name: Optional[str] = None
    owner_email: Optional[str] = None
    share_count: int = 0
    created_at: datetime
    updated_at: datetime


class EvaluationTemplateRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    owner_name: str | None
    section_count: int
    sections: list[str]
    heading_numbers: list[str]
    can_delete: bool


class BriefCreate(BaseModel):
    """Payload for saving a brief.

    ``content`` is the brief's structure and settings in citation format 2
    (``citationsVersion: 2``); the API computes everything about citations.
    ``convert`` is the explicit path for a brief kept in the browser before
    format 2 (the localStorage upload): the legacy content is converted on
    the way in, never read as it is.
    """

    title: str = Field(..., min_length=1, max_length=500)
    query: Optional[str] = Field(None, max_length=5000)
    data_source: Optional[str] = Field(None, max_length=255)
    voice_profile_id: Optional[uuid.UUID] = None
    content: dict
    convert: bool = False

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: dict) -> dict:
        return _validate_research_jsonb(v)


class BriefUpdate(BaseModel):
    """Payload for updating a brief."""

    title: Optional[str] = Field(None, min_length=1, max_length=500)
    query: Optional[str] = Field(None, max_length=5000)
    voice_profile_id: Optional[uuid.UUID] = None
    content: Optional[dict] = None

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: Optional[dict]) -> Optional[dict]:
        return _validate_research_jsonb(v)


BRIEF_GROUPINGS = ("passage", "document-multiple", "document-single")
# A section's markdown; the longest stored section is a few thousand words.
BRIEF_RUN_CONTENT_MAX_CHARS = 200_000


class BriefRunCreate(BaseModel):
    """One research/revise run of a brief section, as the browser streamed it.

    ``sources`` is the agent's source list exactly as the ``sources`` stream
    event carried it; omitted for a run whose text was written against the
    numbers on screen (edit, condense, manual), which then takes the
    section's display sources. ``run_id`` is the assistant run id from the
    stream's ``done`` event, for tracing.
    """

    mode: Literal["generate", "edit", "update", "condense", "manual"]
    content: str = Field(..., max_length=BRIEF_RUN_CONTENT_MAX_CHARS)
    sources: Optional[list] = None
    # For a run without sources: the display numbering (number -> source id)
    # its text was written against.
    based_on: Optional[Dict[str, str]] = None
    run_id: Optional[str] = Field(None, max_length=100)
    # The Brief writing rules that were off for this run, from the stream's
    # ``done`` event (Group Settings > Brief).
    rules_off: Optional[list[str]] = None
    # The brief's sources (search filters) this run was written with, as the
    # labels the stream's ``done`` event reported. None or empty: none.
    source_filters: Optional[list[str]] = Field(None, max_length=40)
    # The search and content settings this run used, as the stream's ``done``
    # event reported them. None: not recorded (runs before briefs had them).
    search_settings: Optional[Dict[str, Any]] = None
    question: Optional[str] = Field(None, max_length=5000)
    instruction: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    note: Optional[str] = Field(None, max_length=2000)
    # A single-section Generate, Edit or Update: the change waits for Keep or
    # Reject (whole-brief runs leave this false).
    review: bool = False

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, v: Optional[list]) -> Optional[list]:
        return _validate_research_jsonb(v)

    @field_validator("source_filters")
    @classmethod
    def validate_source_filters(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is not None and any(len(label) > 2000 for label in v):
            raise ValueError("source_filters labels are at most 2,000 characters")
        return v

    @field_validator("search_settings")
    @classmethod
    def validate_search_settings(
        cls, v: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        from ui.backend.services.brief_search_settings import parse_search_settings

        parse_search_settings(v)
        return v

    @field_validator("rules_off")
    @classmethod
    def validate_rules_off(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        from ui.backend.services.brief_rules import SWITCHABLE_KEYS

        if v is not None and not set(v) <= SWITCHABLE_KEYS:
            raise ValueError("rules_off names an unknown Brief writing rule")
        return v

    def to_run(self) -> dict:
        """The run as ``brief_citations.record_run`` takes it."""
        run: dict = {
            "mode": self.mode,
            "content": self.content,
            "sources": self.sources,
        }
        for key, value in (
            ("basedOn", self.based_on),
            ("runId", self.run_id),
            ("rulesOff", self.rules_off),
            ("sourceFilters", self.source_filters),
            ("searchSettings", self.search_settings),
            ("question", self.question),
            ("instruction", self.instruction),
            ("note", self.note),
            ("review", self.review),
        ):
            if value:
                run[key] = value
        return run


class BriefGroupingUpdate(BaseModel):
    """How the References list is numbered and laid out."""

    grouping: Literal["passage", "document-multiple", "document-single"]


class BriefHighlightsUpdate(BaseModel):
    """Claim highlight matches, by brief-wide source id."""

    highlights: Dict[str, list]

    @field_validator("highlights")
    @classmethod
    def validate_highlights(cls, v: Dict[str, list]) -> Dict[str, list]:
        return _validate_research_jsonb(v)


class BriefCitationsOp(BaseModel):
    """One citation operation on a brief the browser holds (anonymous mode)."""

    content: dict
    op: dict
    session_id: Optional[str] = Field(None, max_length=64)

    @field_validator("content", "op")
    @classmethod
    def validate_payload(cls, v: dict) -> dict:
        return _validate_research_jsonb(v)


class BriefShareTarget(BaseModel):
    """One person or group a brief is shared with."""

    id: uuid.UUID
    name: str
    kind: str  # the user's email, or "Group · N members"
    is_group: bool


class BriefCommentCreate(BaseModel):
    """A new comment, or a reply when ``parent_id`` is set."""

    body: str = Field(min_length=1, max_length=5000)
    # Anchor: which section, and the highlighted text with a little context.
    section_id: Optional[str] = Field(default=None, max_length=64)
    quote: Optional[str] = Field(default=None, max_length=2000)
    quote_prefix: Optional[str] = Field(default=None, max_length=500)
    quote_suffix: Optional[str] = Field(default=None, max_length=500)
    parent_id: Optional[uuid.UUID] = None


class BriefCommentUpdate(BaseModel):
    """Edit a comment's text, or resolve/reopen its thread."""

    body: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    resolved: Optional[bool] = None


class BriefCommentRead(BaseModel):
    """A comment as shown in the brief's comment rail."""

    id: uuid.UUID
    brief_id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    section_id: Optional[str] = None
    quote: Optional[str] = None
    quote_prefix: Optional[str] = None
    quote_suffix: Optional[str] = None
    body: str
    resolved: bool
    author_name: str
    author_email: str
    # True when the signed-in user wrote it (drives Edit/Delete affordances).
    is_mine: bool
    created_at: datetime
    updated_at: datetime


class BriefSourceFilterProblem(BaseModel):
    """A saved filter field this library no longer has (or a malformed one)."""

    field: str
    message: str


class BriefSearchSettingsDescribe(BaseModel):
    """A new brief's search settings, before the brief is saved."""

    data_source: str = Field(..., min_length=1, max_length=200)
    search_settings: Dict[str, Any]


class BriefSearchSettingsDescription(BaseModel):
    """The settings that differ from the user's group defaults, in plain words."""

    labels: List[str]


class BriefRead(BaseModel):
    """Full brief returned by read endpoints."""

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    query: Optional[str] = None
    data_source: Optional[str] = None
    voice_profile_id: Optional[uuid.UUID] = None
    content: dict
    owner_name: Optional[str] = None
    can_edit: bool = True
    shared_with: List[BriefShareTarget] = []
    # Number of whole-brief versions, for the Document History link.
    version_count: int = 0
    # The brief's sources as display labels, and the saved filter fields this
    # library no longer has (research refuses to run until they are removed).
    source_filter_labels: List[str] = []
    source_filter_problems: List[BriefSourceFilterProblem] = []
    # Sections whose current text was written with other sources or search
    # settings than the brief's current ones.
    sections_with_other_sources: List[str] = []
    # The search and content settings research uses: the brief's own over its
    # owner's group defaults, every setting filled in. And the ones that differ
    # from those defaults, in plain words, for the line under the title.
    search_settings: Dict[str, Any] = {}
    search_setting_labels: List[str] = []
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BriefVersionCheck(BaseModel):
    """The citation check that judged a version, as its Log row shows it:
    ``label`` is the display text (verdict counts once complete, else the
    status)."""

    id: uuid.UUID
    status: str
    created_at: datetime
    flagged: Optional[int] = None
    total: Optional[int] = None
    label: str


class BriefVersionItem(BaseModel):
    """One row of a brief's version Log (no content)."""

    number: int
    kind: str
    section_id: Optional[str] = None
    summary: str
    author_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    is_current: bool
    # The newest citation check that judged this version, if any.
    citation_check: Optional[BriefVersionCheck] = None


class BriefVersionSection(BaseModel):
    """One section of a version compared with the version before it: its
    text as readers saw it before and after, and what happened to it."""

    id: str
    title: str
    level: int
    change: Literal["added", "removed", "changed", "unchanged"]
    before: Optional[str] = None
    after: Optional[str] = None
    beforeTitle: Optional[str] = None


class BriefVersionRead(BaseModel):
    """One version of a brief, compared with the version before it."""

    number: int
    kind: str
    summary: str
    author_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    is_current: bool
    previous_number: Optional[int] = None
    title: str
    sections: List[BriefVersionSection]
    settings: List[str]
    can_restore: bool


class BriefListItem(BaseModel):
    """Compact brief for card/list views (omits full content)."""

    id: uuid.UUID
    title: str
    query: Optional[str] = None
    data_source: Optional[str] = None
    voice_profile_id: Optional[uuid.UUID] = None
    section_count: int = 0
    source_count: int = 0
    owner_name: Optional[str] = None
    # Filled in for the admin "All Briefs" list, so it can be searched by user.
    owner_email: Optional[str] = None
    share_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BriefShareCreate(BaseModel):
    """Add a user (by email) or group (by name) to a brief, template or voice."""

    target: str = Field(..., min_length=1, max_length=320)


# ---------------------------------------------------------------------------
# API key schemas
# ---------------------------------------------------------------------------


class ApiKeyCreate(BaseModel):
    """Payload for generating a new API key."""

    label: str = Field("API Key", min_length=1, max_length=255)


class ApiKeyRead(BaseModel):
    """API key as listed to administrators. The key itself is never listed:
    only its hash is stored, and the full key is shown once, when made."""

    id: uuid.UUID
    label: str
    key_prefix: str
    is_active: bool
    created_at: datetime
    created_by_email: Optional[str] = None
    last_used_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ApiKeyCreated(ApiKeyRead):
    """Returned once, at creation time, with the full key. It is not stored,
    so it cannot be shown again."""

    key: str


# ----- Research Assistant Schemas -----


class AssistantModelConfig(BaseModel):
    """LLM configuration for the research assistant."""

    model: str
    max_tokens: int = 2000
    temperature: float = 0.0
    chunk_overlap: int = 800
    chunk_tokens_ratio: float = 0.5


class AssistantSearchSettings(BaseModel):
    """Search settings passed from frontend for assistant searches."""

    dense_weight: Optional[float] = None
    recency_boost: Optional[bool] = None
    recency_weight: Optional[float] = None
    recency_scale_days: Optional[int] = None
    section_types: Optional[list[str]] = None
    keyword_boost_short_queries: Optional[bool] = None
    min_chunk_size: Optional[int] = None
    field_boost_enabled: Optional[bool] = None
    field_boost_fields: Optional[dict[str, float]] = None
    # Wide search: spread each tool search across documents (see search_wide)
    wide_search: Optional[bool] = None
    wide_group_size: Optional[int] = Field(None, ge=1, le=50)
    wide_limit: Optional[int] = Field(None, ge=1, le=1000)
    # From the selected model combo, like reranker_model: how many candidates
    # the reranker scores, and which embedding model searches use.
    rerank_model_page_size: Optional[int] = Field(None, ge=1, le=1000)
    embedding_model: Optional[str] = Field(None, max_length=255)


class BriefOutlineSection(BaseModel):
    """One section of a brief, as its research prompt describes the outline.

    ``content`` is the section's text when it is written, so the prompt can
    say what it already covers; omitted for a section not yet written.
    """

    title: str = Field(..., max_length=BRIEF_HEADING_MAX_CHARS)
    level: Literal[1, 2] = 1
    content: Optional[str] = Field(None, max_length=BRIEF_RUN_CONTENT_MAX_CHARS)


class BriefSectionPrompt(BaseModel):
    """The parts of a Brief section's research prompt.

    The API composes the prompt from these (see
    ``services/brief_section_prompt.py``), so each part keeps the limit it
    has when stored and the chat question stays a short question.
    ``current`` is the index in ``outline`` of the section being written.
    ``draft`` is the section's current text, used by ``update``.
    """

    outline: List[BriefOutlineSection] = Field(
        ..., min_length=1, max_length=BRIEF_MAX_SECTIONS
    )
    current: int = Field(..., ge=0)
    mode: Literal["generate", "update"] = "generate"
    topic: Optional[str] = Field(None, max_length=BRIEF_TOPIC_MAX_CHARS)
    instructions: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    focus: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    draft: Optional[str] = Field(None, max_length=BRIEF_RUN_CONTENT_MAX_CHARS)
    instruction: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    published_after: Optional[str] = Field(None, max_length=40)
    # The voice & tone profile the section is written with. The API looks it
    # up and fills in ``voice_instructions``, refusing a profile the writer
    # cannot use (services/brief_voices.py). The page never sends the text.
    voice_profile_id: Optional[uuid.UUID] = None
    voice_instructions: Optional[str] = Field(
        None, max_length=VOICE_INSTRUCTIONS_MAX_CHARS
    )

    @model_validator(mode="after")
    def current_in_outline(self) -> "BriefSectionPrompt":
        if self.current >= len(self.outline):
            raise ValueError("current must index a section in outline")
        return self


class BriefSurveyPrompt(BaseModel):
    """The parts of the library survey run before a brief's outline is drafted."""

    topic: str = Field(..., min_length=1, max_length=BRIEF_TOPIC_MAX_CHARS)
    instructions: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    # The new brief's sources (search filters) and search settings, checked by
    # the API as when the brief is saved; the brief doesn't exist yet when its
    # outline is drafted.
    source_filters: Optional[dict] = None
    search_settings: Optional[dict] = None


class AssistantChatRequest(BaseModel):
    """Request payload for assistant chat streaming endpoint."""

    query: str = Field(..., max_length=5000)
    thread_id: Optional[str] = None
    data_source: Optional[str] = Field(None, max_length=255)
    model_combo: Optional[str] = Field(None, min_length=1, max_length=255)
    assistant_model_config: Optional[AssistantModelConfig] = None
    reranker_model: Optional[str] = None
    search_settings: Optional[AssistantSearchSettings] = None
    deep_research: bool = False
    # Target length of the written answer, in words. The Brief tab sends its
    # per-section target so the coordinator prompt asks for that length and
    # the token ceiling is raised to fit it. None keeps the prompt's default
    # ("at least 3-4 paragraphs").
    target_words: Optional[int] = Field(None, ge=50, le=5000)
    # Brief only: set when the section being written is a top-level heading
    # with sub-headings. The answer is then a short introduction to these
    # sub-sections: no headings of its own and none of their detail.
    introduces_sub_sections: Optional[
        List[Annotated[str, StringConstraints(min_length=1, max_length=500)]]
    ] = Field(None, min_length=1, max_length=50)
    conversation_history: Optional[List[Dict[str, Any]]] = Field(
        None,
        description=(
            "Prior conversation messages for unauthenticated users. Each "
            "entry has 'role' and 'content'; assistant entries may also "
            "carry 'sources' so citation numbers stay resolvable across "
            "follow-up turns."
        ),
    )
    # Activity row (search_id) this turn's token usage is recorded onto,
    # server-side, when the stream finishes — plus the anonymous session id
    # for owner scoping. Brief sections pass their brief's stable activity
    # id here so all section research accumulates onto one row, and set
    # usage_context='brief' so a newly created row is typed 'brief' rather
    # than 'assistant-deep-research'.
    activity_id: Optional[str] = Field(None, max_length=100)
    session_id: Optional[str] = Field(None, max_length=64)
    usage_context: Optional[str] = Field(None, max_length=32)
    # Brief only: the section being researched. The API writes the research
    # prompt from it, and ``query`` is then the section heading, used for
    # the Activity row and logs.
    brief_section: Optional[BriefSectionPrompt] = None
    # Brief only: the survey before an outline. As with ``brief_section``, the
    # API writes the prompt and ``query`` stays a short label (the topic).
    brief_survey: Optional[BriefSurveyPrompt] = None
    # Brief section research only: the saved brief. The API applies that
    # brief's sources (search filters), read from the stored brief, never
    # from the page.
    brief_id: Optional[uuid.UUID] = None


class ThreadRenameRequest(BaseModel):
    """Request payload for renaming a conversation thread."""

    title: str = Field(..., min_length=1, max_length=500)


class ConversationMessageRead(BaseModel):
    """Single message in a conversation thread."""

    id: uuid.UUID
    thread_id: uuid.UUID
    role: str
    content: str
    sources: Optional[dict] = None
    agent_state: Optional[dict] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationThreadRead(BaseModel):
    """Full conversation thread with messages."""

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    data_source: Optional[str] = None
    metadata_json: Optional[dict] = None
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessageRead] = []

    model_config = {"from_attributes": True}


class ConversationThreadListItem(BaseModel):
    """Compact thread for list views (omits messages)."""

    id: uuid.UUID
    title: str
    data_source: Optional[str] = None
    message_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
