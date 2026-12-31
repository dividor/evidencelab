import config from '../config.json';
import { SearchFilters } from '../types/api';
import type { SearchSettings } from '../types/auth';
import { SUMMARY_RESULT_LIMIT } from './summarySelection';
import { splitFilterValues } from './filterValues';

export interface SearchStateFromURL {
  query: string;
  filters: SearchFilters;
  selectedFilters: Record<string, string[]>;
  rangeFilters: Record<string, { min: string; max: string }>;
  denseWeight: number;
  rerank: boolean;
  recencyBoost: boolean;
  recencyWeight: number;
  recencyScaleDays: number;
  sectionTypes: string[];
  keywordBoostShortQueries: boolean;
  minChunkSize: number;
  semanticHighlighting: boolean;
  autoMinScore: boolean;
  deduplicate: boolean;
  fieldBoost: boolean;
  fieldBoostFields: Record<string, number>;
  wideSearch: boolean;
  wideGroupSize: number;
  wideLimit: number;
  groupByDocument: boolean;
  summaryLimitResults: boolean;
  summaryMaxResults: number;
  summaryTemperature: number;
  model: string | null;
  modelCombo: string | null;
  dataset: string | null;
}

export const DEFAULT_FIELD_BOOST_FIELDS: Record<string, number> = { country: 1, organization: 0.5 };

// The section types Search includes by default. Sourced from
// `config.application.search.default_included_section_types` in config.json so
// Search and the admin TOC Validator share one definition and cannot drift.
// The literal here is only a safety net for a config.json missing the key.
export const DEFAULT_SECTION_TYPES: string[] =
  (config.application as any).search?.default_included_section_types ?? [
    'executive_summary',
    'context',
    'methodology',
    'findings',
    'conclusions',
    'recommendations',
    'other',
  ];

/** Hardcoded system defaults for all search/content settings. */
export const SYSTEM_DEFAULTS: Required<SearchSettings> = {
  denseWeight: 0.8,
  rerank: true,
  recencyBoost: false,
  recencyWeight: 0.15,
  recencyScaleDays: 365,
  sectionTypes: DEFAULT_SECTION_TYPES,
  keywordBoostShortQueries: true,
  minChunkSize: 100,
  semanticHighlighting: true,
  autoMinScore: false,
  deduplicate: true,
  fieldBoost: true,
  fieldBoostFields: { ...DEFAULT_FIELD_BOOST_FIELDS },
  wideSearch: false,
  wideGroupSize: 5,
  wideLimit: 20,
  groupByDocument: false,
  summaryLimitResults: true,
  summaryMaxResults: SUMMARY_RESULT_LIMIT,
  summaryTemperature: 0,
  briefTargetWords: null,
  greetingMessage: '',
};

/**
 * Merge search_settings from multiple groups (first non-null per key wins).
 * Returns a partial SearchSettings with only the overridden keys.
 */
export const mergeGroupSettings = (
  groups: Array<{ search_settings?: SearchSettings | null }>
): SearchSettings => {
  const merged: Record<string, unknown> = {};
  for (const group of groups) {
    const settings = group.search_settings;
    if (!settings) continue;
    for (const [key, value] of Object.entries(settings)) {
      if (value !== undefined && value !== null && !(key in merged)) {
        merged[key] = value;
      }
    }
  }
  return merged as SearchSettings;
};

// A comma inside a value arrives escaped (`\,`), so the value stays whole.
const parseFilterParam = (params: URLSearchParams, key: string): string[] =>
  splitFilterValues(params.get(key));

const parseFloatParam = (
  params: URLSearchParams,
  key: string,
  defaultValue: number
): number => {
  const value = params.get(key);
  return value === null ? defaultValue : parseFloat(value);
};

const parseIntParam = (
  params: URLSearchParams,
  key: string,
  defaultValue: number
): number => {
  const value = params.get(key);
  return value === null ? defaultValue : parseInt(value, 10);
};

const parseBooleanParam = (
  params: URLSearchParams,
  key: string,
  defaultValue: boolean
): boolean => {
  const value = params.get(key);
  return value === null ? defaultValue : value === 'true';
};

const parseSectionTypes = (
  params: URLSearchParams,
  defaultSectionTypes: string[]
): string[] => {
  const sectionTypesParam = params.get('sections');
  return sectionTypesParam && sectionTypesParam.trim()
    ? sectionTypesParam.split(',').filter((item) => item.trim())
    : defaultSectionTypes;
};

const isDynamicFilterKey = (key: string): boolean =>
  key.startsWith('src_') || key.startsWith('tag_');

const isRangeParam = (key: string): boolean =>
  isDynamicFilterKey(key) && (key.endsWith('_min') || key.endsWith('_max'));

// Names in the page address are anyone's text, so they are collected in Maps
// and become objects at the end with Object.fromEntries. Writing them with
// `object[name] = value` would let a name such as `__proto__` reach the
// object's prototype instead of becoming a property.
const parseDynamicParams = (
  params: URLSearchParams,
  filters: Map<string, string>,
  selectedFilters: Map<string, string[]>,
  rangeFilters: Map<string, { min: string; max: string }>
): void => {
  for (const [key, value] of params.entries()) {
    if (!value || !isDynamicFilterKey(key)) continue;

    if (isRangeParam(key)) {
      const base = key.slice(0, -4);
      const range = rangeFilters.get(base) ?? { min: '', max: '' };
      rangeFilters.set(
        base,
        key.endsWith('_min') ? { ...range, min: value } : { ...range, max: value }
      );
      filters.set(key, value);
    } else if (!filters.has(key)) {
      filters.set(key, value);
      selectedFilters.set(key, parseFilterParam(params, key));
    }
  }
};

const parseFilters = (
  params: URLSearchParams,
  coreFields: string[]
): {
  filters: SearchFilters;
  selectedFilters: Record<string, string[]>;
  rangeFilters: Record<string, { min: string; max: string }>;
} => {
  const filters = new Map<string, string>();
  const selectedFilters = new Map<string, string[]>();
  const rangeFilters = new Map<string, { min: string; max: string }>();

  for (const field of coreFields) {
    const value = params.get(field);
    if (value) {
      filters.set(field, value);
      selectedFilters.set(field, parseFilterParam(params, field));
    } else {
      selectedFilters.set(field, []);
    }
  }

  parseDynamicParams(params, filters, selectedFilters, rangeFilters);

  return {
    filters: Object.fromEntries(filters),
    selectedFilters: Object.fromEntries(selectedFilters),
    rangeFilters: Object.fromEntries(rangeFilters),
  };
};

const parseFieldBoostFields = (params: URLSearchParams): Record<string, number> => {
  const raw = params.get('field_boost_fields');
  if (!raw) return { ...DEFAULT_FIELD_BOOST_FIELDS };
  const result = new Map<string, number>();
  for (const item of raw.split(',')) {
    const trimmed = item.trim();
    if (!trimmed) continue;
    const colonIdx = trimmed.indexOf(':');
    if (colonIdx > 0) {
      const field = trimmed.slice(0, colonIdx);
      const weight = parseFloat(trimmed.slice(colonIdx + 1));
      result.set(field, isNaN(weight) ? 0.5 : weight);
    } else {
      result.set(trimmed, 0.5);
    }
  }
  return result.size > 0 ? Object.fromEntries(result) : { ...DEFAULT_FIELD_BOOST_FIELDS };
};

/**
 * Group defaults layered over the system defaults. Group settings are stored
 * as JSON, so a key can be present with a null value; nulls fall through to
 * the system default.
 */
const resolveDefaults = (groupDefaults?: SearchSettings): Required<SearchSettings> => {
  const overrides = Object.fromEntries(
    Object.entries(groupDefaults ?? {}).filter(([, value]) => value !== null && value !== undefined),
  );
  return { ...SYSTEM_DEFAULTS, ...overrides } as Required<SearchSettings>;
};

export const getSearchStateFromURL = (
  coreFields: string[],
  defaultSectionTypes: string[],
  groupDefaults?: SearchSettings
): SearchStateFromURL => {
  const params = new URLSearchParams(window.location.search);
  const { filters, selectedFilters, rangeFilters } = parseFilters(params, coreFields);

  // For each setting: URL param wins, then group default, then system default.
  const d = resolveDefaults(groupDefaults);

  return {
    query: params.get('q') || '',
    filters,
    selectedFilters,
    rangeFilters,
    denseWeight: parseFloatParam(params, 'weight', d.denseWeight),
    rerank: parseBooleanParam(params, 'rerank', d.rerank),
    recencyBoost: parseBooleanParam(params, 'recency', d.recencyBoost),
    recencyWeight: parseFloatParam(params, 'recency_weight', d.recencyWeight),
    recencyScaleDays: parseIntParam(params, 'recency_scale', d.recencyScaleDays),
    sectionTypes: parseSectionTypes(params, groupDefaults?.sectionTypes ?? defaultSectionTypes),
    keywordBoostShortQueries: parseBooleanParam(params, 'keyword_boost', d.keywordBoostShortQueries),
    minChunkSize: parseIntParam(params, 'min_chunk_size', d.minChunkSize),
    semanticHighlighting: parseBooleanParam(params, 'highlight', d.semanticHighlighting),
    autoMinScore: parseBooleanParam(params, 'auto_min_score', d.autoMinScore),
    deduplicate: parseBooleanParam(params, 'deduplicate', d.deduplicate),
    fieldBoost: parseBooleanParam(params, 'field_boost', d.fieldBoost),
    fieldBoostFields: parseFieldBoostFields(params),
    wideSearch: parseBooleanParam(params, 'wide', d.wideSearch),
    wideGroupSize: parseIntParam(params, 'wide_group_size', d.wideGroupSize),
    wideLimit: parseIntParam(params, 'wide_limit', d.wideLimit),
    groupByDocument: parseBooleanParam(params, 'group_by_doc', d.groupByDocument),
    summaryLimitResults: parseBooleanParam(params, 'summary_limit', d.summaryLimitResults),
    summaryMaxResults: parseIntParam(params, 'summary_max', d.summaryMaxResults),
    summaryTemperature: parseFloatParam(params, 'summary_temp', d.summaryTemperature),
    model: params.get('model'),
    modelCombo: params.get('model_combo'),
    dataset: params.get('dataset'),
  };
};

const setParamIfNonEmpty = (
  params: URLSearchParams,
  key: string,
  value?: string | null
): void => {
  if (value) {
    params.set(key, value);
  }
};

const setParamIfDefined = (
  params: URLSearchParams,
  key: string,
  value?: string | number | boolean | null
): void => {
  if (value !== undefined && value !== null) {
    params.set(key, value.toString());
  }
};

const setParamIfNotDefault = (
  params: URLSearchParams,
  key: string,
  value: number | undefined,
  defaultValue: number
): void => {
  if (value !== undefined && value !== defaultValue) {
    params.set(key, value.toString());
  }
};

const setParamIfFalse = (
  params: URLSearchParams,
  key: string,
  value?: boolean
): void => {
  if (value === false) {
    params.set(key, 'false');
  }
};

const setParamIfTrue = (
  params: URLSearchParams,
  key: string,
  value?: boolean
): void => {
  if (value) {
    params.set(key, 'true');
  }
};

const setFilterParams = (params: URLSearchParams, filters: SearchFilters): void => {
  for (const [field, value] of Object.entries(filters)) {
    if (value) {
      params.set(field, value);
    }
  }
};

export const buildSearchURL = (
  query: string,
  filters: SearchFilters,
  denseWeight?: number,
  rerank?: boolean,
  recencyBoost?: boolean,
  recencyWeight?: number,
  recencyScaleDays?: number,
  sectionTypes?: string[],
  keywordBoostShortQueries?: boolean,
  minChunkSize?: number,
  semanticHighlighting?: boolean,
  autoMinScore?: boolean,
  deduplicate?: boolean,
  model?: string | null,
  modelCombo?: string | null,
  dataset?: string | null,
  fieldBoost?: boolean,
  fieldBoostFields?: Record<string, number>,
  wideSearch?: boolean,
  wideGroupSize?: number,
  wideLimit?: number,
  summaryLimitResults?: boolean,
  summaryMaxResults?: number,
  summaryTemperature?: number,
  groupByDocument?: boolean
): string => {
  const params = new URLSearchParams();
  setParamIfNonEmpty(params, 'q', query);
  setFilterParams(params, filters);
  setParamIfNotDefault(params, 'weight', denseWeight, 0.8);
  setParamIfDefined(params, 'rerank', rerank);
  setParamIfTrue(params, 'recency', recencyBoost);
  setParamIfNotDefault(params, 'recency_weight', recencyWeight, 0.15);
  setParamIfNotDefault(params, 'recency_scale', recencyScaleDays, 365);
  if (sectionTypes && sectionTypes.length > 0) {
    params.set('sections', sectionTypes.join(','));
  }
  setParamIfFalse(params, 'keyword_boost', keywordBoostShortQueries);
  setParamIfNotDefault(params, 'min_chunk_size', minChunkSize, 100);
  setParamIfFalse(params, 'highlight', semanticHighlighting);
  setParamIfTrue(params, 'auto_min_score', autoMinScore);
  setParamIfFalse(params, 'deduplicate', deduplicate);
  setParamIfFalse(params, 'field_boost', fieldBoost);
  if (fieldBoostFields && Object.keys(fieldBoostFields).length > 0) {
    const encoded = Object.entries(fieldBoostFields)
      .map(([field, weight]) => `${field}:${weight}`)
      .join(',');
    params.set('field_boost_fields', encoded);
  }
  setParamIfTrue(params, 'wide', wideSearch);
  setParamIfNotDefault(params, 'wide_group_size', wideGroupSize, SYSTEM_DEFAULTS.wideGroupSize);
  setParamIfNotDefault(params, 'wide_limit', wideLimit, SYSTEM_DEFAULTS.wideLimit);
  setParamIfFalse(params, 'summary_limit', summaryLimitResults);
  setParamIfNotDefault(params, 'summary_max', summaryMaxResults, SYSTEM_DEFAULTS.summaryMaxResults);
  setParamIfNotDefault(params, 'summary_temp', summaryTemperature, SYSTEM_DEFAULTS.summaryTemperature);
  setParamIfTrue(params, 'group_by_doc', groupByDocument);
  setParamIfNonEmpty(params, 'model', model);
  setParamIfNonEmpty(params, 'model_combo', modelCombo);
  setParamIfNonEmpty(params, 'dataset', dataset);
  return params.toString();
};
