import uuid
from typing import Annotated, Any, Dict, List, Optional

from pydantic import BaseModel, Field, StringConstraints

from ui.backend.auth.schemas import (
    BRIEF_PROMPT_MAX_CHARS,
    TARGET_WORDS_MAX,
    TARGET_WORDS_MIN,
)


class SearchResult(BaseModel):
    id: Optional[str] = None
    chunk_id: str
    doc_id: str
    document_title: Optional[str] = None
    data_source: Optional[str] = None
    text: str
    page_num: int
    chunk_elements: Optional[List[Dict[str, Any]]] = None
    headings: List[str]
    section_type: Optional[str] = None
    score: float
    item_types: Optional[List[str]] = None
    bbox: Optional[List] = None
    elements: Optional[List[Dict[str, Any]]] = None
    table_data: Optional[Dict[str, Any]] = None
    tables: Optional[List[Dict[str, Any]]] = None
    images: Optional[List[Dict[str, Any]]] = None
    title: str
    organization: Optional[str] = None
    year: Optional[str] = None
    file_format: Optional[str] = None
    metadata: Dict[str, Any] = {}
    sys_parsed_folder: Optional[str] = None
    sys_filepath: Optional[str] = None
    sys_full_summary: Optional[str] = None
    language: Optional[str] = None
    pdf_url: Optional[str] = None
    report_url: Optional[str] = None

    class Config:
        extra = "allow"


class ModelConfig(BaseModel):
    name: str
    description: str
    is_default: bool


class SearchResponse(BaseModel):
    results: List[SearchResult]
    total: int
    query: str
    filters: Optional[Dict[str, List[str]]] = None
    facets: Optional[Any] = None


class FacetValue(BaseModel):
    value: str
    count: int
    organization: Optional[str] = None
    published_year: Optional[str] = None


class RangeInfo(BaseModel):
    min: float
    max: float


class Facets(BaseModel):
    facets: Dict[str, List[FacetValue]]
    filter_fields: Dict[str, str]
    range_fields: Dict[str, RangeInfo] = {}
    # Only with ``count_documents=true``: how many searchable documents match
    # the filters sent, out of how many (a Brief's sources dialog shows both).
    matching_documents: Optional[int] = None
    total_documents: Optional[int] = None


class HighlightBox(BaseModel):
    page: int
    bbox: Dict[str, float]
    text: str


class HighlightResponse(BaseModel):
    highlights: List[HighlightBox]
    total: int


class HighlightMatch(BaseModel):
    start: int
    end: int
    text: str
    match_type: str
    word: Optional[str] = None
    similarity: Optional[float] = None


class SummaryModelConfig(BaseModel):
    model: str
    max_tokens: int
    temperature: float
    chunk_overlap: int
    chunk_tokens_ratio: float


class LlmUsagePayload(BaseModel):
    """Token usage reported for one LLM call (activity-log field shape)."""

    llm_model: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None


class UnifiedHighlightRequest(BaseModel):
    query: str
    text: str
    highlight_type: str = "both"
    semantic_threshold: float = 0.4
    min_sentence_length_ratio: float = 1.5
    semantic_model_config: Optional[SummaryModelConfig] = None
    # The browser session, so the LLM usage of a visitor who is not signed in
    # is added to that visitor's total for the day.
    session_id: Optional[str] = None


class UnifiedHighlightResponse(BaseModel):
    highlighted_text: str
    matches: List[HighlightMatch]
    total: int
    types_returned: List[str]


class AISummaryRequest(BaseModel):
    query: str
    results: List[SearchResult]
    max_results: int = 20
    summary_model: Optional[str] = None
    summary_model_config: Optional[SummaryModelConfig] = None
    # Sampling temperature chosen by the user or their team (0 = precise,
    # higher = more creative). When set it overrides the model combo's own.
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    # Activity row (search_id) this summary's token usage is recorded onto,
    # server-side, when generation finishes — plus the anonymous session id
    # for owner scoping. Drill-down summaries reuse the parent search's id so
    # their usage accumulates onto the same row.
    search_id: Optional[str] = None
    session_id: Optional[str] = None


class TranslateRequest(BaseModel):
    text: str
    target_language: str
    source_language: Optional[str] = None


class AISummaryResponse(BaseModel):
    summary: str
    query: str
    results_count: int
    prompt: str = ""
    usage: Optional[LlmUsagePayload] = None


class LLMConfig(BaseModel):
    name: str
    model: str
    provider: str
    inference_provider: Optional[str] = None
    # False for a model that refuses a temperature (it is called without one).
    supports_temperature: bool = True


class LLMDefaults(BaseModel):
    """config.json's model for each AI job (in the default model combo, and the
    site's translation model): what a group gets when Group Settings > LLMs
    leaves the job on "Default"."""

    summary: Optional[str] = None
    brief: Optional[str] = None
    judge: Optional[str] = None
    citation_check: Optional[str] = None
    translation: Optional[str] = None


class ModelComboConfig(BaseModel):
    # Marks the combo a visitor starts on. config.json already carries this
    # flag and pipeline.db.get_default_model_combo() honours it, but the
    # response model dropped it, so the UI could not see it and fell back to
    # whichever combo came first in the file.
    default: Optional[bool] = None
    embedding_model: str
    embedding_model_id: Optional[str] = None
    embedding_model_location: Optional[str] = None
    sparse_model: Optional[str] = None
    sparse_model_location: Optional[str] = None
    summarization_model: SummaryModelConfig
    semantic_highlighting_model: SummaryModelConfig
    reranker_model: str
    rerank_model_page_size: Optional[int] = None
    summarization_model_location: Optional[str] = None
    semantic_highlighting_location: Optional[str] = None
    reranker_model_location: Optional[str] = None


class TocUpdate(BaseModel):
    toc_classified: str


class DocumentMetadataUpdate(BaseModel):
    toc_approved: Optional[bool] = None


# ---------------------------------------------------------------------------
# Brief tab — research-brief outline generation
# ---------------------------------------------------------------------------


class BriefHeading(BaseModel):
    """A single outline heading. ``level`` is 1 (section) or 2 (sub-section)."""

    title: str
    level: int = 1


class BriefSourceSample(BaseModel):
    """A trimmed corpus result used to ground outline generation in real content."""

    title: Optional[str] = None
    organization: Optional[str] = None
    year: Optional[str] = None
    snippet: Optional[str] = None


class BriefOutlineRequest(BaseModel):
    question: str  # the brief topic; the response title echoes this
    data_source: str
    model: Optional[str] = None
    # Optional author guidance and desired section count that steer the headings.
    instructions: Optional[str] = None
    num_headings: Optional[int] = None
    # Optional sample of the most relevant corpus material (from a prior /search)
    # so the outline reflects what the system actually contains.
    sources: Optional[List[BriefSourceSample]] = None
    # The brief's stable activity id (+ anonymous session id) so outline LLM
    # usage is recorded server-side onto the brief's activity row.
    activity_id: Optional[str] = None
    session_id: Optional[str] = None


class BriefOutlineResponse(BaseModel):
    title: str
    headings: List[BriefHeading]


class BriefReviseRequest(BaseModel):
    document_instructions: Optional[str] = Field(
        None, max_length=BRIEF_PROMPT_MAX_CHARS
    )
    section_instructions: Optional[str] = Field(None, max_length=BRIEF_PROMPT_MAX_CHARS)
    target_words: Optional[int] = Field(None, ge=TARGET_WORDS_MIN, le=TARGET_WORDS_MAX)
    # The section's current markdown (with its inline [n] citation markers).
    content: str
    # The user's edit instruction (what to change).
    instruction: str
    data_source: str
    model: Optional[str] = None
    # The voice & tone profile applied to the rewritten text. The API looks it
    # up and refuses one the writer cannot use (services/brief_voices.py).
    voice_profile_id: Optional[uuid.UUID] = None
    # Sent by pages from before the API looked profiles up; refused.
    voice_instructions: Optional[str] = None
    # Set when the section is a top-level heading's introduction to these
    # sub-sections: the revision keeps it an introduction (no headings, none
    # of the sub-sections' detail).
    introduces_sub_sections: Optional[
        List[Annotated[str, StringConstraints(min_length=1, max_length=500)]]
    ] = Field(None, min_length=1, max_length=50)
    # The brief's stable activity id (+ anonymous session id) so revise LLM
    # usage is recorded server-side onto the brief's activity row.
    activity_id: Optional[str] = None
    session_id: Optional[str] = None


class BriefReviseResponse(BaseModel):
    content: str
