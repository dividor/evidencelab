import type { ReactNode } from 'react';
import type { SearchFilters } from './types/api';

/**
 * The model combination to show: the one picked, if this data source offers
 * it, else the default, else the placeholder "Models".
 */
export const resolveModelCombo = (
  selected: string | null,
  available: string[],
  defaultCombo: string | null | undefined,
): string => {
  if (selected && available.includes(selected)) return selected;
  return defaultCombo || 'Models';
};

/**
 * The query string for /facets: every filter that has a value, the data
 * source, and the search text when one is given (trimmed).
 */
export const buildFacetParams = (
  filters: SearchFilters,
  dataSource: string,
  query?: string,
): URLSearchParams => {
  const params = new URLSearchParams();
  for (const [field, value] of Object.entries(filters)) {
    if (value) {
      params.append(field, value);
    }
  }
  params.append('data_source', dataSource);
  if (query && query.trim()) {
    params.append('q', query.trim());
  }
  return params;
};

const UNREACHABLE_STATUSES = new Set([502, 503, 504]);

/** True when a failed request means the proxy could not reach the API. */
export const isBackendUnreachable = (error: any): boolean =>
  UNREACHABLE_STATUSES.has(error?.response?.status);

/** The tab's content once the data source's config has loaded, its placeholder before. */
export const contentOnceLoaded = (loading: boolean, placeholder: ReactNode, content: ReactNode): ReactNode =>
  loading ? placeholder : content;
