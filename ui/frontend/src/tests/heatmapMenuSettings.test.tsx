import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { HeatmapTabContent } from '../components/app/HeatmapTabContent';
import { buildHeatmapMenus, latestYears, openingView, type HeatmapSettings } from '../components/app/heatmapMenus';
import type { Facets, FacetValue } from '../types/api';

vi.mock('../components/SearchResultsList', () => ({
  SearchResultsList: () => <div>Search Results</div>,
}));

const values = (count: number, name: string): FacetValue[] =>
  Array.from({ length: count }, (_, i) => ({ value: `${name} ${i + 1}`, count: 1 }));
const years = (from: number, to: number): FacetValue[] =>
  Array.from({ length: to - from + 1 }, (_, i) => ({ value: String(to - i), count: 1 }));

const QUERY = 'Search query';
const YEAR_FIELD = 'published_year';
const CATEGORY = 'Category';
const YEAR = 'Year Published';
const TYPE = 'Document Type';
const REGION = 'Region';
const COUNTRY = 'Country';

const FACETS: Facets = {
  filter_fields: {
    title: 'Document Title',
    category: CATEGORY,
    published_year: YEAR,
    document_type: TYPE,
    region: REGION,
    country: COUNTRY,
    tag_theme: 'Themes',
  },
  facets: {
    title: [],
    category: values(3, CATEGORY),
    published_year: years(2017, 2026),
    document_type: values(4, 'Type'),
    region: values(5, REGION),
    country: values(40, COUNTRY),
    tag_theme: values(6, 'Theme'),
  },
};

const SETTINGS: HeatmapSettings = {
  rows: ['queries', 'category', 'region', 'country', 'published_year', 'document_type'],
  columns: ['category', 'region', 'country', 'published_year', 'document_type'],
  default_row: 'region',
  default_column: 'published_year',
  default_latest_years: 5,
};
const LATEST_FIVE = ['2022', '2023', '2024', '2025', '2026'];
const STANDARD_ROWS = [
  QUERY, 'Report Title', CATEGORY, YEAR, TYPE, REGION, COUNTRY, 'Themes',
];

const baseProps = {
  selectedDomain: 'wfp',
  loadingConfig: false,
  facetsDataSource: 'wfp',
  filtersExpanded: true,
  onToggleFiltersExpanded: vi.fn(),
  onClearFilters: vi.fn(),
  filters: {},
  selectedFilters: {},
  collapsedFilters: new Set<string>(),
  expandedFilterLists: new Set<string>(),
  filterSearchTerms: {},
  titleSearchResults: [],
  facetSearchResults: {},
  onRemoveFilter: vi.fn(),
  onToggleFilter: vi.fn(),
  onFilterSearchTermChange: vi.fn(),
  onToggleFilterListExpansion: vi.fn(),
  onFilterValuesChange: vi.fn(),
  searchModel: null,
  searchDenseWeight: 0.8,
  onSearchDenseWeightChange: vi.fn(),
  keywordBoostShortQueries: true,
  onKeywordBoostChange: vi.fn(),
  semanticHighlighting: true,
  onSemanticHighlightingChange: vi.fn(),
  minScore: 0,
  maxScore: 1,
  onMinScoreChange: vi.fn(),
  rerankEnabled: true,
  onRerankToggle: vi.fn(),
  recencyBoostEnabled: false,
  onRecencyBoostToggle: vi.fn(),
  recencyWeight: 0.15,
  onRecencyWeightChange: vi.fn(),
  recencyScaleDays: 365,
  onRecencyScaleDaysChange: vi.fn(),
  rerankModel: null,
  rerankModelPageSize: null,
  minChunkSize: 100,
  onMinChunkSizeChange: vi.fn(),
  sectionTypes: ['executive_summary'],
  onSectionTypesChange: vi.fn(),
  autoMinScore: false,
  onAutoMinScoreToggle: vi.fn(),
  deduplicateEnabled: false,
  onDeduplicateToggle: vi.fn(),
  wideSearch: false,
  onWideSearchToggle: vi.fn(),
  wideGroupSize: 5,
  onWideGroupSizeChange: vi.fn(),
  wideLimit: 20,
  onWideLimitChange: vi.fn(),
  groupByDocument: false,
  onGroupByDocumentToggle: vi.fn(),
  summaryLimitResults: true,
  onSummaryLimitResultsChange: vi.fn(),
  summaryMaxResults: 20,
  onSummaryMaxResultsChange: vi.fn(),
  summaryTemperature: 0,
  onSummaryTemperatureChange: vi.fn(),
  fieldBoostEnabled: false,
  onFieldBoostToggle: vi.fn(),
  fieldBoostFields: {},
  onFieldBoostFieldsChange: vi.fn(),
  selectedModelCombo: 'Azure Foundry',
  dataSource: 'wfp',
  selectedDoc: null,
  onResultClick: vi.fn(),
  onOpenMetadata: vi.fn(),
  onLanguageChange: vi.fn(),
};

const labels = (options: { label: string }[]) => options.map(({ label }) => label);
const select = (label: string) => screen.getByLabelText(label) as HTMLSelectElement;
const menu = (label: string) => Array.from(select(label).options).map((option) => option.text);
const address = () => new URLSearchParams(window.location.search);
const renderAt = (path: string, props: Partial<React.ComponentProps<typeof HeatmapTabContent>> = {}) => {
  window.history.replaceState(null, '', path);
  return render(<HeatmapTabContent {...baseProps} facets={FACETS} heatmapSettings={SETTINGS} {...props} />);
};
const opened = (row: string, column: string) =>
  waitFor(() => expect([address().get('hm_row'), address().get('hm_col')]).toEqual([row, column]));

describe('buildHeatmapMenus', () => {
  test('without settings keeps the filter order, hides wide columns and opens on type by year', () => {
    const menus = buildHeatmapMenus(FACETS, undefined);
    expect(labels(menus.rowMenu)).toEqual(STANDARD_ROWS);
    expect(labels(menus.columnMenu)).toEqual([CATEGORY, YEAR, TYPE, REGION, 'Themes']);
    expect([menus.defaultRow, menus.defaultColumn, menus.problem]).toEqual(['document_type', 'published_year', null]);
  });

  test('with lists shows exactly those fields, in that order, whatever their number of values', () => {
    const menus = buildHeatmapMenus(FACETS, SETTINGS);
    expect(labels(menus.rowMenu)).toEqual([
      QUERY, CATEGORY, REGION, COUNTRY, YEAR, TYPE,
    ]);
    expect(labels(menus.columnMenu)).toEqual([CATEGORY, REGION, COUNTRY, YEAR, TYPE]);
    expect(menus.problem).toBeNull();
  });

  test('names the fields it cannot use and opens on the first field in the menu', () => {
    const menus = buildHeatmapMenus(FACETS, {
      rows: ['region', 'regoin'], columns: ['title', 'category'], default_row: 'country', default_column: 'category',
    });
    expect(labels(menus.rowMenu)).toEqual([REGION]);
    expect(menus.defaultRow).toBe('region');
    expect(menus.problem).toContain("name fields it can't use: regoin, title, country.");
  });

  test('reports no problem before the fields have loaded', () => {
    expect(buildHeatmapMenus(null, SETTINGS).problem).toBeNull();
  });
});

describe('openingView', () => {
  const menus = buildHeatmapMenus(FACETS, SETTINGS);

  test('without a link opens on the defaults', () => {
    expect(openingView(menus, null, null)).toEqual({ row: 'region', column: YEAR_FIELD, isLink: false });
  });

  test("uses a link's fields, and the default for one the data source does not have", () => {
    expect(openingView(menus, 'tag_theme', 'nonsense')).toEqual({ row: 'tag_theme', column: YEAR_FIELD, isLink: true });
  });
});

describe('latestYears', () => {
  test('takes the most recent years that have documents, oldest first', () => {
    const withGap = [...years(2017, 2023), { value: '2026', count: 2 }, { value: 'Unknown', count: 1 }];
    expect(latestYears(withGap, 3)).toEqual(['2022', '2023', '2026']);
  });

  test('is empty without a limit, or when there are no more years than the limit', () => {
    expect(latestYears(years(2017, 2026), undefined)).toEqual([]);
    expect(latestYears(years(2024, 2026), 5)).toEqual([]);
  });
});

describe('Heatmapper with its own settings', () => {
  test('opens on the configured rows, columns and latest years', async () => {
    renderAt('/heatmap');
    await opened('region', 'published_year');
    expect(select('Rows').value).toBe('region');
    expect(menu('Rows')[0]).toBe(QUERY);
    expect(menu('Rows')).not.toContain('Report Title');
    expect(menu('Columns')).toContain(COUNTRY);
    await waitFor(() => expect(address().get('published_year')).toBe(LATEST_FIVE.join(',')));
    expect(screen.getByText('2022')).toBeInTheDocument();
    expect(screen.queryByText('2021')).toBeNull();
  });

  test('leaves the filter panel in its own order', async () => {
    const { container } = renderAt('/heatmap?hm_row=queries&hm_col=document_type');
    await opened('queries', 'document_type');
    const panel = within(container.querySelector('.global-filters-column') as HTMLElement);
    const order = [CATEGORY, YEAR, REGION, COUNTRY].map((name) => panel.getAllByText(name)[0]);
    order.slice(1).forEach((element, i) => {
      expect(order[i].compareDocumentPosition(element)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    });
  });

  test('a shared link opens as it was shared, on a field the menus leave out and with every year', async () => {
    renderAt('/heatmap?hm_row=tag_theme&hm_col=published_year');
    await opened('tag_theme', 'published_year');
    expect(select('Rows').selectedOptions[0].text).toBe('Themes');
    expect(screen.getByText('2017')).toBeInTheDocument();
    expect(address().has('published_year')).toBe(false);
  });

  test('Clear filters shows every year and takes the years out of the address', async () => {
    renderAt('/heatmap');
    await waitFor(() => expect(address().get('published_year')).toBe(LATEST_FIVE.join(',')));
    fireEvent.click(screen.getByRole('button', { name: /clear/i }));
    await waitFor(() => expect(screen.getByText('2017')).toBeInTheDocument());
    expect(address().has('published_year')).toBe(false);
  });

  test('the chosen rows and years stay when the fields are loaded again', async () => {
    const { rerender } = renderAt('/heatmap');
    await opened('region', 'published_year');
    fireEvent.change(select('Rows'), { target: { value: 'category' } });
    rerender(<HeatmapTabContent {...baseProps} facets={{ ...FACETS }} heatmapSettings={SETTINGS} />);
    await opened('category', 'published_year');
    expect(address().get('published_year')).toBe(LATEST_FIVE.join(','));
  });

  test('picking another data source opens on that source, without the last one\'s years', async () => {
    const { rerender } = renderAt('/heatmap');
    await waitFor(() => expect(address().get('published_year')).toBe(LATEST_FIVE.join(',')));
    rerender(
      <HeatmapTabContent {...baseProps} facets={{ ...FACETS }} dataSource="other" facetsDataSource="other" />,
    );
    await opened('document_type', 'published_year');
    expect(menu('Rows')).toEqual(STANDARD_ROWS);
    expect(address().has('published_year')).toBe(false);
  });

  test('says which configured fields it cannot use', async () => {
    renderAt('/heatmap', { heatmapSettings: { ...SETTINGS, rows: ['region', 'nonsense'] } });
    expect(await screen.findByRole('alert')).toHaveTextContent("name fields it can't use: nonsense.");
  });
});
