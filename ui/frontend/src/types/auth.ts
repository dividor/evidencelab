
/** TypeScript types for user authentication and permissions. */

export interface AuthUser {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  /** Computed by backend (first_name + last_name). Read-only. */
  display_name: string | null;
  is_active: boolean;
  is_verified: boolean;
  is_superuser: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface SearchSettings {
  denseWeight?: number;
  rerank?: boolean;
  recencyBoost?: boolean;
  recencyWeight?: number;
  recencyScaleDays?: number;
  sectionTypes?: string[];
  keywordBoostShortQueries?: boolean;
  minChunkSize?: number;
  semanticHighlighting?: boolean;
  autoMinScore?: boolean;
  deduplicate?: boolean;
  fieldBoost?: boolean;
  fieldBoostFields?: Record<string, number>;
  /** Wide search: spread results across documents (see wideGroupSize / wideLimit). */
  wideSearch?: boolean;
  /** Wide search: max results per document. */
  wideGroupSize?: number;
  /** Wide search: number of documents to return. */
  wideLimit?: number;
  /** Search screen: show one collapsed row per document, expandable to its excerpts. */
  groupByDocument?: boolean;
  /** AI summary: cap the results it is built from (off = use every result). */
  summaryLimitResults?: boolean;
  /** AI summary: the cap, when summaryLimitResults is on. */
  summaryMaxResults?: number;
  /** AI summary: sampling temperature, 0 (precise) to 1 (creative). */
  summaryTemperature?: number;
  /** Brief: default section length target in words for new briefs (null = no target). */
  briefTargetWords?: number | null;
  greetingMessage?: string;
}

/**
 * Team defaults for document summaries generated in the app (Documents
 * screen). Unset keys fall back to the data source's config; they never apply
 * to summaries written by the pipeline.
 */
export interface DocumentSummaryDefaults {
  /** 'map_reduce' or 'single_prompt'. */
  docSummaryMode?: string;
  /** Section types whose text is summarised. */
  docSummarySectionTypes?: string[];
  /** The summary prompt (what the summary must contain). */
  docSummaryPrompt?: string;
}

/**
 * A group's model choices (Group Settings > LLMs): supported_llms keys that
 * override config.json's model for each AI job. Unset keys use config.json.
 */
export interface GroupLlmChoices {
  embeddingModel?: string;
  /** The model that writes the search AI summary. */
  summaryModel?: string;
  /** The model that writes Briefs (outline, sections and edits). */
  briefModel?: string;
  /** The model that judges evaluations and the Brief citation check. */
  judgeModel?: string;
  /** The model that checks citations before Assistant and Brief results are shown. */
  citationCheckModel?: string;
  /** The model that translates, when the site translates with an AI model. */
  translationModel?: string;
}

/** Overrides for conversations in the Assistant tab. */
export interface AssistantGroupSettings {
  model?: string;
  temperature?: number;
  maxTokens?: number;
  planningPrompt?: string;
  answerPrompt?: string;
  planningInstructions?: string;
  answerInstructions?: string;
  searches?: number;
  searchesPerStream?: number;
  deepSearches?: number;
  deepSearchesPerStream?: number;
  deepResearchByDefault?: boolean;
  citationCheck?: boolean;
}

/**
 * The full /users/me/effective-settings payload: search settings plus the
 * per-group feature-tab visibility/labels (merged across the user's groups by
 * the backend; see components/layout/tabConfig.ts). Kept separate from
 * SearchSettings so `tabs` doesn't leak into the search-defaults setters.
 */
export interface EffectiveSettings extends SearchSettings, DocumentSummaryDefaults, GroupLlmChoices {
  tabs?: Record<string, { enabled?: boolean; label?: string | null }>;
  personalEnvironmentalImpact?: boolean;
  assistantDeepResearchByDefault?: boolean;
}

export interface UserGroup {
  id: string;
  name: string;
  description: string | null;
  is_default: boolean;
  created_at: string;
  datasource_keys: string[];
  member_count: number;
  search_settings?: (EffectiveSettings & GroupLlmChoices & {
    assistant?: AssistantGroupSettings;
    briefSectionPrompt?: string;
    briefCitationCheck?: boolean;
    // Group Settings > Brief: the writing rules an administrator switched, by rule key.
    briefRules?: Record<string, boolean>;
  }) | null;
  summary_prompt?: string | null;
}

export interface GroupMember {
  id: string;
  email: string;
  display_name: string | null;
  is_active: boolean;
}

export interface LoginCredentials {
  username: string; // fastapi-users uses 'username' for email
  password: string;
}

export interface RegisterData {
  email: string;
  password: string;
  first_name?: string;
  last_name?: string;
}

export interface AuthState {
  user: AuthUser | null;
  token: string | null;
  isLoading: boolean;
  isAuthenticated: boolean;
}

export interface AuthContextValue extends AuthState {
  login: (credentials: LoginCredentials) => Promise<void>;
  register: (data: RegisterData) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  /** True when a previously authenticated session has expired (401 or inactivity). */
  sessionExpired: boolean;
  /** Set after a successful email verification via ?verify= URL param. */
  verificationMessage: string | null;
  clearVerificationMessage: () => void;
  /** Token from ?reset-password= URL param; opens modal in reset mode. */
  resetPasswordToken: string | null;
  clearResetPasswordToken: () => void;
}
