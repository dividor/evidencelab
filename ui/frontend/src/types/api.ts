export interface TableCell {
  text: string;
  is_header?: boolean;
  col_span?: number;
  row_span?: number;
}

export interface TableData {
  num_rows: number;
  num_cols: number;
  rows: TableCell[][];
  page?: number;
  bbox?: number[];
  position_hint?: number;
  image_path?: string;
  image_size?: number[];
}

export interface ImageData {
  path: string;
  page?: number;
  bbox?: number[];
  position_hint?: number;
}

export interface ElementData {
  type: string;  // e.g., "TextItem", "picture", "TableItem"
  label: string; // e.g., "section_header", "text", "picture"
  text: string;  // Text content (for TextItem)
  page: number;
  bbox: number[];
  position_hint: number;
}

// Unified element in a chunk - can be text, image, or table
// All elements are sorted by document order (page, then position_hint)
export interface ChunkElement {
  element_type: 'text' | 'image' | 'table';
  key?: string;
  // Text element fields
  text?: string;  // Actual text content for text elements
  label?: string;
  is_reference?: boolean; // True if this is a footnote/endnote
  inline_references?: Array<{  // Inline reference markers within text
    number: number;
    position: number;
    pattern: string;
  }>;
  // Image element fields
  path?: string;
  // Table element fields
  num_rows?: number;
  num_cols?: number;
  rows?: TableCell[][];
  image_path?: string;
  image_size?: number[];
  // Common fields for all elements
  page: number;
  bbox?: number[];
  position_hint: number;
}

export interface SearchResult {
  chunk_id: string;
  doc_id: string;
  text: string;
  page_num: number;
  chunk_elements?: ChunkElement[]; // Unified array with all elements (text, images, tables)
  headings: string[];
  score: number;
  // Backward compatibility fields
  bbox?: any;
  elements?: ElementData[];
  item_types?: string[];
  table_data?: TableData;
  tables?: TableData[];
  images?: ImageData[];
  semanticMatches?: Array<{
    start: number;
    end: number;
    matchedText: string;
    similarity?: number;
  }>;
  // Translation fields
  translated_snippet?: string;
  translated_title?: string;
  translated_headings_display?: string;
  translated_language?: string;
  /** Why the last translation request failed, ready to show the user. */
  translation_error?: string;
  translatedSemanticMatches?: Array<{
    start: number;
    end: number;
    matchedText: string;
    similarity?: number;
  }>;
  // Core fields for backward compatibility
  title: string;
  organization?: string;
  year?: string;
  // System fields
  sys_parsed_folder?: string;
  sys_filepath?: string;
  // ALL document metadata as flexible JSON - any field can appear here
  metadata: Record<string, any>;
  // Allow any additional fields to be passed through
  [key: string]: any;
}

export interface ModelConfig {
  name: string;
  description: string;
  is_default: boolean;
}

export interface ModelComboConfig {
  /** Marks the combo a visitor starts on (config.json ui_model_combos.<name>.default). */
  default?: boolean;
  embedding_model: string;
  embedding_model_id?: string;
  embedding_model_location?: string;
  sparse_model?: string;
  sparse_model_location?: string;
  summarization_model: SummaryModelConfig;
  semantic_highlighting_model: SummaryModelConfig;
  assistant_model?: SummaryModelConfig;
  assistant_model_location?: string;
  reranker_model: string;
  rerank_model_page_size?: number;
  summarization_model_location?: string;
  semantic_highlighting_location?: string;
  reranker_model_location?: string;
}

export interface SummaryModelConfig {
  model: string;
  max_tokens: number;
  temperature: number;
  chunk_overlap: number;
  chunk_tokens_ratio: number;
}

// Research Assistant types
export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  sources?: SourceReference[];
  toolCalls?: SearchToolCall[];
  agentState?: AgentState;
  createdAt: string;
}

export interface SourceReference {
  chunkId: string;
  docId: string;
  title: string;
  text: string;
  score: number;
  page?: number;
  index?: number;
  evidenceIndex?: number;
  bbox?: any;
  headings?: string[];
  // Public source links (document-level), supplied by the assistant/brief
  // stream so the Word export can link citations to the actual PDF instead of
  // the in-app deep link.
  pdfUrl?: string;
  reportUrl?: string;
  // LLM semantic-highlight matches within the excerpt body (offsets relative
  // to the text after the heading-breadcrumb line): the part of the excerpt
  // that supports the citing claim. Absent → render the full excerpt plain.
  semanticMatches?: Array<{ start: number; end: number; matchedText?: string }>;
  // Per-claim LLM highlight matches: one entry per sentence citing this source
  // (`claim` is the normalized sentence), so a source cited in several places
  // shows the snippets for the sentence actually hovered.
  claimMatches?: Array<{
    claim: string;
    matches: Array<{ start: number; end: number; matchedText?: string }>;
  }>;
  // Other chunks of the same document cited in the same section. Display
  // combines a document's chunks under one number, so the hover card looks
  // across these to show the chunk that actually supports the hovered claim.
  variants?: SourceReference[];
  // Brief display sources only (set by the API): the brief-wide source id
  // behind this number, the agent's own number(s) for it in the section, and
  // the run that returned it — the trace from a displayed `[n]` back to the
  // agent's original output.
  sourceId?: string;
  agentIndices?: number[];
  runId?: string | null;
}

export interface AgentState {
  phase: string;
  searchQueries?: string[];
  iterationCount?: number;
}

export interface SearchResultCard {
  title: string;
  text: string;
}

export interface SearchToolCall {
  query: string;
  resultCount: number;
  results?: SearchResultCard[];
  stream?: string;
  reason?: string;
}

export interface ThreadListItem {
  id: string;
  title: string;
  dataSource: string;
  messageCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface AssistantConfig {
  enabled: boolean;
  maxSearchResults: number;
  maxIterations: number;
}

export interface SearchResponse {
  results: SearchResult[];
  total: number;
  query: string;
  filters?: Record<string, string[]>;
}

export interface FacetValue {
  value: string;
  count: number;
  label?: string;  // Display text when it differs from the raw filter value (e.g. taxonomy names)
  organization?: string;  // For title facets - associated org
  published_year?: string;  // For title facets - associated year
}

export interface RangeInfo {
  min: number;
  max: number;
}

export interface Facets {
  facets: Record<string, FacetValue[]>;  // core_field_name -> facet values
  filter_fields: Record<string, string>;  // core_field_name -> display label
  range_fields?: Record<string, RangeInfo>;  // numerical fields with min/max
  // Only when asked for with count_documents=true: the searchable documents
  // matching the filters sent, out of how many.
  matching_documents?: number | null;
  total_documents?: number | null;
}

export interface HighlightBox {
  page: number;
  bbox: {
    l: number;
    r: number;
    t: number;
    b: number;
  };
  text: string;
  isTextMatch?: boolean; // true for local text search matches (bright highlight)
  semanticMatches?: Array<{
    start: number;
    end: number;
    matchedText: string;
    similarity?: number;
  }>;
  highlightedText?: string; // HTML with <em> tags from unified highlight API
}

export interface HighlightResponse {
  highlights: HighlightBox[];
  total: number;
}

/** A node in the drilldown exploration tree */
export interface DrilldownNode {
  id: string;
  label: string;
  summary: string;
  prompt: string;
  results: SearchResult[];
  translatedText: string | null;
  translatedLang: string | null;
  expanded: boolean;
  children: DrilldownNode[];
}

// Dynamic search filters using core field names
export interface SearchFilters {
  [coreField: string]: string | undefined;
}

/** One classified-TOC section flagged by the TOC validator */
export interface TocValidationSection {
  title: string;
  label: string;
  page: number | null;
}

/**
 * Result of the admin TOC validator check for a single document: whether every
 * section inside the human-set main-body page range uses a section type that
 * Search includes by default.
 */
export interface TocValidationResult {
  doc_id: string;
  status: 'pass' | 'fail' | 'skipped';
  range_start: number | null;
  range_end: number | null;
  sections_in_range: number;
  num_excluded: number;
  excluded_section_types: string[];
  excluded_sections: TocValidationSection[];
  reasons: string[];
  validated_at: string;
  validated_by: string | null;
}
