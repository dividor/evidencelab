import type { Facets, FacetValue } from '../../types/api';

/**
 * A data source's `heatmap` block in config.json. Every key is optional; a data
 * source without the block keeps the standard menus and opening view.
 */
export interface HeatmapSettings {
  /** The Rows menu, in order: filter fields, "queries" and "title". */
  rows?: string[];
  /** The Columns menu, in order: filter fields. */
  columns?: string[];
  default_row?: string;
  default_column?: string;
  /** Open on only the most recent years that have documents. */
  default_latest_years?: number;
}

export interface HeatmapOption {
  value: string;
  label: string;
}

export interface HeatmapMenus {
  rowMenu: HeatmapOption[];
  columnMenu: HeatmapOption[];
  /** Every field a link may open on, including those left out of the menus. */
  rowFields: HeatmapOption[];
  columnFields: HeatmapOption[];
  /** What the Heatmapper opens on; always in the menu once fields are loaded. */
  defaultRow: string;
  defaultColumn: string;
  /** What is wrong with the `heatmap` block, in words, or null. */
  problem: string | null;
}

// Without a `columns` list, a field with more values than this is left out of
// the Columns menu, because the grid would be too wide to read.
const MAX_STANDARD_COLUMN_VALUES = 20;

const QUERY_AND_TITLE_ROWS: HeatmapOption[] = [
  { value: 'queries', label: 'Search query' },
  { value: 'title', label: 'Report Title' },
];

const fieldOptions = (facets: Facets | null): HeatmapOption[] =>
  Object.entries(facets?.filter_fields ?? {})
    .filter(([value]) => value !== 'title')
    .map(([value, label]) => ({ value, label }));

/**
 * The names of all filter fields, joined by spaces. One string, so loading the
 * same fields again compares as equal and nothing that depends on it re-runs.
 */
export const filterFieldNames = (facets: Facets | null): string =>
  Object.keys(facets?.filter_fields ?? {}).join(' ');

const fitsStandardColumns = (field: string, facets: Facets | null): boolean => {
  if (field === 'published_year') return true;
  const values = facets?.facets?.[field];
  return !values || values.length <= MAX_STANDARD_COLUMN_VALUES;
};

const includes = (options: HeatmapOption[], value: string): boolean =>
  options.some((option) => option.value === value);

const pickOptions = (keys: string[], available: HeatmapOption[]): HeatmapOption[] =>
  keys.flatMap((key) => available.filter((option) => option.value === key));

const openingField = (menu: HeatmapOption[], wanted: string): string =>
  menu.length === 0 || includes(menu, wanted) ? wanted : menu[0].value;

const addMissing = (options: HeatmapOption[], more: HeatmapOption[]): HeatmapOption[] => [
  ...options,
  ...more.filter((option) => !includes(options, option.value)),
];

const describeProblem = (
  settings: HeatmapSettings,
  menus: Omit<HeatmapMenus, 'problem'>,
  available: { rows: HeatmapOption[]; columns: HeatmapOption[] },
): string | null => {
  const unknown = [
    ...(settings.rows ?? []).filter((key) => !includes(available.rows, key)),
    ...(settings.columns ?? []).filter((key) => !includes(available.columns, key)),
  ];
  if (settings.default_row && !includes(menus.rowMenu, settings.default_row)) {
    unknown.push(settings.default_row);
  }
  if (settings.default_column && !includes(menus.columnMenu, settings.default_column)) {
    unknown.push(settings.default_column);
  }
  if (unknown.length === 0) return null;
  const names = Array.from(new Set(unknown)).join(', ');
  return `The Heatmapper settings for this data source name fields it can't use: ${names}. `
    + 'Ask an administrator to correct the "heatmap" settings in config.json.';
};

/** The Rows and Columns menus, and the view the Heatmapper opens on. */
export const buildHeatmapMenus = (
  facets: Facets | null,
  settings: HeatmapSettings | undefined,
): HeatmapMenus => {
  const fields = fieldOptions(facets);
  const standardRows = [...QUERY_AND_TITLE_ROWS, ...fields];
  const standardColumns = fields.filter(({ value }) => fitsStandardColumns(value, facets));
  const rowMenu = settings?.rows ? pickOptions(settings.rows, standardRows) : standardRows;
  const columnMenu = settings?.columns ? pickOptions(settings.columns, fields) : standardColumns;
  const menus = {
    rowMenu,
    columnMenu,
    rowFields: standardRows,
    columnFields: addMissing(columnMenu, standardColumns),
    defaultRow: openingField(rowMenu, settings?.default_row ?? 'document_type'),
    defaultColumn: openingField(columnMenu, settings?.default_column ?? 'published_year'),
  };
  const problem = settings && facets
    ? describeProblem(settings, menus, { rows: standardRows, columns: fields })
    : null;
  return { ...menus, problem };
};

/**
 * The menu, plus the field in use when a link opened the Heatmapper on one the
 * menu leaves out, so the menu always names what the grid shows.
 */
export const menuWithCurrent = (
  menu: HeatmapOption[],
  fields: HeatmapOption[],
  current: string,
): HeatmapOption[] => addMissing(menu, fields.filter((option) => option.value === current));

/** The field in use while the data source has it, else the opening one. */
export const availableDimension = (
  current: string,
  opening: string,
  fields: HeatmapOption[],
): string => (includes(fields, current) ? current : opening);

/**
 * What the Heatmapper opens on. A link's row and column win, even when the
 * menus leave them out; anything else opens on the data source's defaults.
 */
export const openingView = (
  menus: HeatmapMenus,
  linkRow: string | null,
  linkColumn: string | null,
): { row: string; column: string; isLink: boolean } => ({
  row: availableDimension(linkRow ?? '', menus.defaultRow, menus.rowFields),
  column: availableDimension(linkColumn ?? '', menus.defaultColumn, menus.columnFields),
  isLink: Boolean(linkRow || linkColumn),
});

/**
 * The `count` most recent years that have documents. Empty when no limit is set
 * or there are no more years than that, so nothing needs filtering.
 */
export const latestYears = (years: FacetValue[] | undefined, count: number | undefined): string[] => {
  if (!count || !years) return [];
  const numeric = Array.from(new Set(years.map(({ value }) => value)))
    .filter((value) => value !== '' && Number.isFinite(Number(value)))
    .sort((a, b) => Number(b) - Number(a));
  return numeric.length > count ? numeric.slice(0, count).reverse() : [];
};
