import axios from 'axios';
import API_BASE_URL from '../../config';
import { Facets } from '../../types/api';
import { joinFilterValues } from '../../utils/filterValues';
import { BriefSearchSettings, BriefSearchSettingsValues, BriefSourceFilters } from './briefTypes';

/** The filter panel's own state: ticked values, and from–to text per range field. */
export interface SourceSelection {
  selected: Record<string, string[]>;
  ranges: Record<string, { min: string; max: string }>;
}

export const EMPTY_SELECTION: SourceSelection = { selected: {}, ranges: {} };

// Free-text title search matches words, not values, so it isn't offered as a
// source for a whole brief (the API refuses it too).
const EXCLUDED_FIELDS = new Set(['title']);

/** The facets without the fields a brief can't use as sources. */
export const sourceFacets = (facets: Facets): Facets => ({
  ...facets,
  filter_fields: Object.fromEntries(
    Object.entries(facets.filter_fields).filter(([field]) => !EXCLUDED_FIELDS.has(field)),
  ),
});

const toNumber = (text: string): number | null => {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
};

/** The saved shape for what the panel has ticked; null when nothing is. */
export const toSourceFilters = (selection: SourceSelection): BriefSourceFilters | null => {
  const values = Object.fromEntries(
    Object.entries(selection.selected).filter(([, list]) => list.length > 0),
  );
  const ranges = Object.fromEntries(
    Object.entries(selection.ranges)
      .map(([field, r]) => [field, { min: toNumber(r.min), max: toNumber(r.max) }] as const)
      .filter(([, r]) => r.min !== null || r.max !== null),
  );
  if (!Object.keys(values).length && !Object.keys(ranges).length) return null;
  return { version: 1, values, ranges };
};

/** The panel state for saved sources. */
export const toSelection = (filters: BriefSourceFilters | null | undefined): SourceSelection => ({
  selected: { ...(filters?.values ?? {}) },
  ranges: Object.fromEntries(
    Object.entries(filters?.ranges ?? {}).map(([field, r]) => [
      field,
      { min: r.min == null ? '' : String(r.min), max: r.max == null ? '' : String(r.max) },
    ]),
  ),
});

/** The sources minus one field (a field the library no longer has). */
export const withoutField = (
  filters: BriefSourceFilters | null,
  field: string,
): BriefSourceFilters | null => {
  if (!filters) return null;
  const values = Object.fromEntries(Object.entries(filters.values).filter(([key]) => key !== field));
  const ranges = Object.fromEntries(Object.entries(filters.ranges).filter(([key]) => key !== field));
  if (!Object.keys(values).length && !Object.keys(ranges).length) return null;
  return { version: 1, values, ranges };
};

/** Search's own ticks and ranges, as a selection for this library's fields. */
export const selectionFromSearch = (
  selected: Record<string, string[]>,
  ranges: Record<string, { min: string; max: string }>,
): SourceSelection => ({
  selected: Object.fromEntries(
    Object.entries(selected).filter(([field, list]) => !EXCLUDED_FIELDS.has(field) && list.length),
  ),
  ranges: Object.fromEntries(
    Object.entries(ranges).filter(([, r]) => r.min.trim() || r.max.trim()),
  ),
});

/** Facet values and counts for a library, given what is ticked, and how many
 *  searchable reports match. Values are sent the way Search sends them. */
export const fetchSourceFacets = async (
  dataSource: string,
  selection: SourceSelection,
): Promise<Facets> => {
  const params = new URLSearchParams();
  for (const [field, values] of Object.entries(selection.selected)) {
    if (values.length) params.append(field, joinFilterValues(values));
  }
  for (const [field, range] of Object.entries(selection.ranges)) {
    if (range.min.trim()) params.append(`${field}_min`, range.min.trim());
    if (range.max.trim()) params.append(`${field}_max`, range.max.trim());
  }
  params.append('data_source', dataSource);
  params.append('count_documents', 'true');
  const { data } = await axios.get<Facets>(`${API_BASE_URL}/facets?${params}`);
  return data;
};

/** Settings as the brief saves them. */
export const toSavedSettings = (values: BriefSearchSettingsValues): BriefSearchSettings => ({
  version: 1,
  ...values,
});

/** The settings of a brief that isn't saved yet that differ from the user's
 *  group defaults, as the API words them (the brief page uses the same words). */
export const describeSearchSettings = async (
  dataSource: string,
  settings: BriefSearchSettingsValues,
): Promise<string[]> => {
  const { data } = await axios.post<{ labels: string[] }>(
    `${API_BASE_URL}/briefs/search-settings/describe`,
    { data_source: dataSource, search_settings: toSavedSettings(settings) },
  );
  return data.labels;
};
