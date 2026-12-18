import type { MockInstance } from 'vitest';
import React from 'react';
import axios from 'axios';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { HeatmapTabContent } from '../components/app/HeatmapTabContent';
import { Facets } from '../types/api';
import { splitFilterValues } from '../utils/filterValues';

// The real FiltersPanel is rendered here: these tests exercise the side
// filters (checkboxes, "Clear filters") that feed the heatmap's cell requests.
vi.mock('../components/SearchResultsList', () => ({
  SearchResultsList: () => <div>Search Results</div>,
}));

const GENERATE_HEATMAP = 'Generate Heatmap';
const SDG1_LABEL = 'SDG1 - No Poverty';
const GIRLS_EDUCATION = 'girls education';
const TUNE_QUERY = /Tune your heatmap using a search query/;
const GRID_QUERY_PLACEHOLDER = 'Add a search query to filter the results for your heatmap ...';

const buildFacets = (): Facets => ({
  facets: {
    published_year: [{ value: '2024', count: 5 }],
    document_type: [{ value: 'IAHE', count: 2 }, { value: 'Activity', count: 3 }],
    country: [{ value: 'Kenya', count: 4 }],
    region: [{ value: 'Asia and the Pacific', count: 3 }, { value: 'Eastern and Southern Africa', count: 2 }],
    tag_sdg: [
      { value: 'sdg1 - SDG1 - No Poverty', count: 3 },
      { value: 'sdg2 - SDG2 - Zero Hunger', count: 2 },
      { value: 'sdg4 - SDG4 - Quality Education', count: 1 },
    ],
  },
  filter_fields: {
    published_year: 'Year Published',
    document_type: 'Document Type',
    country: 'Country',
    region: 'Region',
    tag_sdg: 'United Nations Sustainable Development Goals',
  },
});

const noop = () => undefined;
const baseProps = {
  selectedDomain: 'wfp',
  loadingConfig: false,
  facetsDataSource: 'wfp',
  filtersExpanded: true,
  onToggleFiltersExpanded: noop,
  onClearFilters: vi.fn(),
  facets: buildFacets(),
  filters: {},
  selectedFilters: {},
  collapsedFilters: new Set<string>(),
  expandedFilterLists: new Set<string>(),
  filterSearchTerms: {},
  titleSearchResults: [],
  facetSearchResults: {},
  onRemoveFilter: noop,
  onToggleFilter: noop,
  onFilterSearchTermChange: noop,
  onToggleFilterListExpansion: noop,
  onFilterValuesChange: noop,
  searchModel: null,
  searchDenseWeight: 0.8,
  onSearchDenseWeightChange: noop,
  keywordBoostShortQueries: true,
  onKeywordBoostChange: noop,
  semanticHighlighting: true,
  onSemanticHighlightingChange: noop,
  minScore: 0,
  maxScore: 1,
  onMinScoreChange: noop,
  rerankEnabled: false,
  onRerankToggle: noop,
  recencyBoostEnabled: false,
  onRecencyBoostToggle: noop,
  recencyWeight: 0.15,
  onRecencyWeightChange: noop,
  recencyScaleDays: 365,
  onRecencyScaleDaysChange: noop,
  rerankModel: null,
  rerankModelPageSize: null,
  minChunkSize: 0,
  onMinChunkSizeChange: noop,
  sectionTypes: [],
  onSectionTypesChange: noop,
  autoMinScore: false,
  onAutoMinScoreToggle: noop,
  deduplicateEnabled: true,
  onDeduplicateToggle: noop,
  wideSearch: false,
  onWideSearchToggle: noop,
  wideGroupSize: 5,
  onWideGroupSizeChange: noop,
  wideLimit: 20,
  onWideLimitChange: noop,
  groupByDocument: false,
  onGroupByDocumentToggle: noop,
  summaryLimitResults: true,
  onSummaryLimitResultsChange: noop,
  summaryMaxResults: 20,
  onSummaryMaxResultsChange: noop,
  summaryTemperature: 0,
  onSummaryTemperatureChange: noop,
  fieldBoostEnabled: false,
  onFieldBoostToggle: noop,
  fieldBoostFields: {},
  onFieldBoostFieldsChange: noop,
  selectedModelCombo: 'Azure Foundry',
  dataSource: 'wfp',
  selectedDoc: null,
  onResultClick: noop,
  onOpenMetadata: noop,
  onLanguageChange: noop,
};

const cellRequestParams = (getSpy: MockInstance) =>
  getSpy.mock.calls
    .map(([url]) => String(url))
    .filter((url) => /\/(doc)?search\?/.test(url))
    .map((url) => new URLSearchParams(url.split('?')[1]));

const openCountryFilter = () => {
  // Filter sections start collapsed; the header toggles the checkbox list.
  const header = screen.getAllByText('Country').find((el) => el.classList.contains('filter-section-title'));
  fireEvent.click(header!.parentElement as HTMLElement);
};

const setGridQuery = (value: string) => {
  fireEvent.click(screen.getByRole('button', { name: TUNE_QUERY }));
  fireEvent.change(screen.getByPlaceholderText(GRID_QUERY_PLACEHOLDER), { target: { value } });
};

const cellTexts = (container: HTMLElement) =>
  Array.from(container.querySelectorAll('td.heatmap-cell')).map((cell) => cell.textContent);

const resultsWithScores = (scores: number[]) => ({
  data: {
    results: scores.map((score, index) => ({
      chunk_id: `c${index}`,
      doc_id: `d${index}`,
      text: '',
      page_num: 1,
      headings: [],
      score,
      title: `Doc ${index}`,
      year: '2024',
      organization: 'WFP',
    })),
  },
});

describe('Heatmap side filters', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/heatmap');
  });

  test('a side-panel selection is sent with every cell request and "Clear filters" removes it', async () => {
    const getSpy = vi.spyOn(axios, 'get').mockResolvedValue({ data: { results: [] } });
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    try {
      render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());

      openCountryFilter();
      const kenya = screen.getByLabelText(/Kenya/) as HTMLInputElement;
      fireEvent.click(kenya);
      expect(kenya.checked).toBe(true);

      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellRequestParams(getSpy).length).toBeGreaterThan(0));
      await waitFor(() => expect(screen.getByRole('button', { name: GENERATE_HEATMAP })).toBeEnabled());
      for (const params of cellRequestParams(getSpy)) {
        expect(params.get('country')).toBe('Kenya');
      }
      getSpy.mockClear();

      // Regression: the button used to clear only the parent's copy of the
      // filters, so the next run still sent country=Kenya.
      fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
      expect(baseProps.onClearFilters).toHaveBeenCalled();
      expect((screen.getByLabelText(/Kenya/) as HTMLInputElement).checked).toBe(false);

      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellRequestParams(getSpy).length).toBeGreaterThan(0));
      for (const params of cellRequestParams(getSpy)) {
        expect(params.get('country')).toBeNull();
      }
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('the sensitivity cutoff survives a filter-only re-run and resets when the query changes', async () => {
    // Run 1: scores 0.9/0.5/0.1 → auto cutoff 0.74 → one document per cell.
    // Run 2 (filter only): scores 0.5/0.4 → nothing above 0.74 → empty cells.
    // Run 3 (new query): same scores → cutoff recomputed (0.48) → one document.
    let scores = [0.9, 0.5, 0.1];
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) =>
      /\/search\?/.test(String(url))
        ? Promise.resolve(resultsWithScores(scores))
        : Promise.resolve({ data: [] })
    );
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    try {
      const { container } = render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      setGridQuery(GIRLS_EDUCATION);

      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellTexts(container)).toEqual(['1', '1']));

      scores = [0.5, 0.4];
      openCountryFilter();
      fireEvent.click(screen.getByLabelText(/Kenya/));
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(screen.getByRole('button', { name: GENERATE_HEATMAP })).toBeEnabled());
      await waitFor(() => expect(cellTexts(container)).toEqual(['0', '0']));

      scores = [0.5, 0.4];
      fireEvent.change(screen.getByPlaceholderText(GRID_QUERY_PLACEHOLDER), { target: { value: 'school feeding' } });
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellTexts(container)).toEqual(['1', '1']));
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('the sensitivity moved by hand is kept for a filter-only re-run', async () => {
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) =>
      /\/search\?/.test(String(url))
        ? Promise.resolve(resultsWithScores([0.9, 0.5, 0.1]))
        : Promise.resolve({ data: [] })
    );
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    try {
      const { container } = render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      setGridQuery(GIRLS_EDUCATION);
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellTexts(container)).toEqual(['1', '1']));

      // The slider is inverted (right = more results); its value maps to a
      // cutoff of min + max - value. Move it to include every result.
      const slider = container.querySelector('#heatmap-cutoff') as HTMLInputElement;
      fireEvent.change(slider, { target: { value: String(0.9 + 0.1 - 0.05) } });
      await waitFor(() => expect(cellTexts(container)).toEqual(['3', '3']));

      openCountryFilter();
      fireEvent.click(screen.getByLabelText(/Kenya/));
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(screen.getByRole('button', { name: GENERATE_HEATMAP })).toBeEnabled());
      expect(cellTexts(container)).toEqual(['3', '3']);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('narrowing a taxonomy axis in the row/column filter keeps only the picked values', async () => {
    // Regression: the modal listed SDGs by their clean name while the axis and
    // the selection used the raw "sdg1 - SDG1 - …" value, so ticking a goal
    // appended a name that never matched and every column stayed.
    const getSpy = vi.spyOn(axios, 'get').mockResolvedValue({ data: { results: [] } });
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    try {
      render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      fireEvent.change(screen.getByLabelText('Rows'), { target: { value: 'region' } });
      fireEvent.change(screen.getByLabelText('Columns'), { target: { value: 'tag_sdg' } });
      await waitFor(() => expect(screen.getAllByText(SDG1_LABEL).length).toBeGreaterThan(0));

      fireEvent.click(screen.getByRole('button', { name: 'Filter United Nations Sustainable Development Goals' }));
      // Everything starts selected; clear, then keep a single goal.
      fireEvent.click(screen.getByLabelText('Select all'));
      const noPoverty = screen.getByLabelText(/SDG1 - No Poverty/) as HTMLInputElement;
      fireEvent.click(noPoverty);
      expect(noPoverty.checked).toBe(true);
      expect((screen.getByLabelText(/SDG2 - Zero Hunger/) as HTMLInputElement).checked).toBe(false);
      fireEvent.click(screen.getByRole('button', { name: 'Done' }));

      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(screen.getByRole('button', { name: GENERATE_HEATMAP })).toBeEnabled());
      const params = cellRequestParams(getSpy);
      // Two regions × the one remaining SDG column, sent as the raw value.
      expect(params).toHaveLength(2);
      for (const cell of params) {
        expect(cell.get('tag_sdg')).toBe('sdg1 - SDG1 - No Poverty');
      }
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });
});

const axiosFailure = (status: number, headers: Record<string, string> = {}) =>
  Object.assign(new Error(`Request failed with status code ${status}`), {
    isAxiosError: true,
    response: { status, headers, data: {} },
  });

describe('Heatmap cell request failures', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/heatmap');
  });

  test('a rate-limited cell is retried after Retry-After and loads without an error', async () => {
    // One 429 per cell (two cells), then success: the grid completes cleanly.
    const limitedUrls = new Set<string>();
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) => {
      const key = String(url);
      if (!/\/(doc)?search\?/.test(key)) return Promise.resolve({ data: [] });
      if (!limitedUrls.has(key)) {
        limitedUrls.add(key);
        return Promise.reject(axiosFailure(429, { 'retry-after': '0' }));
      }
      return Promise.resolve(resultsWithScores([0.9, 0.5]));
    });
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    try {
      const { container } = render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      setGridQuery(GIRLS_EDUCATION);
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellTexts(container)).toEqual(['1', '1']));
      await waitFor(() => expect(screen.getByRole('button', { name: GENERATE_HEATMAP })).toBeEnabled());
      expect(screen.queryByText(/failed to load/i)).toBeNull();
      // Each cell was requested twice: the limited attempt and the retry.
      expect(cellRequestParams(getSpy)).toHaveLength(4);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('a server error is not retried and the message says how many cells failed', async () => {
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) =>
      /\/(doc)?search\?/.test(String(url))
        ? Promise.reject(axiosFailure(500))
        : Promise.resolve({ data: [] })
    );
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      expect(
        await screen.findByText('2 of 2 grid cells failed to load: the server returned errors (details in the browser console).')
      ).toBeInTheDocument();
      expect(cellRequestParams(getSpy)).toHaveLength(2);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
      errorSpy.mockRestore();
    }
  });

  test('the console message keeps a percent sign in a row value as it is', async () => {
    const facets = buildFacets();
    facets.facets.document_type = [{ value: '100%s funded', count: 2 }];
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) =>
      /\/(doc)?search\?/.test(String(url))
        ? Promise.reject(axiosFailure(500))
        : Promise.resolve({ data: [] })
    );
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      render(<HeatmapTabContent {...baseProps} facets={facets} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await screen.findByText(/1 of 1 grid cells? failed to load/);

      const cellMessages = errorSpy.mock.calls.filter(([message]) =>
        String(message).startsWith('Heatmap cell')
      );
      expect(cellMessages).toEqual([
        ['Heatmap cell %s failed (HTTP %s):', '100%s funded::2024', 500, expect.any(Error)],
      ]);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
      errorSpy.mockRestore();
    }
  });

  test('cells that stay rate limited report the rate limit', async () => {
    const getSpy = vi.spyOn(axios, 'get').mockImplementation((url) =>
      /\/(doc)?search\?/.test(String(url))
        ? Promise.reject(axiosFailure(429, { 'retry-after': '0' }))
        : Promise.resolve({ data: [] })
    );
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      render(<HeatmapTabContent {...baseProps} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      expect(
        await screen.findByText('2 of 2 grid cells failed to load: the search rate limit was reached. Wait a minute and generate again.')
      ).toBeInTheDocument();
      // 1 attempt + 3 retries per cell.
      expect(cellRequestParams(getSpy)).toHaveLength(8);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
      errorSpy.mockRestore();
    }
  });
});

// Regression: names with commas (SDG9, SDG16, "Congo, Dem. Rep.") were sent raw,
// and the API split them on the comma, so their cells and filters matched nothing.
describe('Heatmap values that contain commas', () => {
  const SDG16 = 'SDG16 - Peace, Justice and Strong Institutions';
  const SDG16_SENT = 'SDG16 - Peace\\, Justice and Strong Institutions';
  const CONGO = 'Congo, Dem. Rep.';

  const commaFacets = (): Facets => {
    const facets = buildFacets();
    return {
      ...facets,
      facets: {
        ...facets.facets,
        tag_sdg: [{ value: SDG16, count: 2 }, { value: SDG1_LABEL, count: 3 }],
        country: [{ value: CONGO, count: 4 }, { value: 'Kenya', count: 2 }],
      },
    };
  };

  const mockRequests = () => ({
    getSpy: vi.spyOn(axios, 'get').mockResolvedValue({ data: { results: [] } }),
    postSpy: vi.spyOn(axios, 'post').mockResolvedValue({ data: {} }),
  });

  test('a column value with a comma is sent whole, escaped, in its cell requests', async () => {
    window.history.replaceState(null, '', '/heatmap?hm_row=document_type&hm_col=tag_sdg');
    const { getSpy, postSpy } = mockRequests();
    try {
      render(<HeatmapTabContent {...baseProps} facets={commaFacets()} />);
      const generate = screen.getByRole('button', { name: GENERATE_HEATMAP });
      await waitFor(() => expect(generate).toBeEnabled());
      fireEvent.click(generate);
      await waitFor(() =>
        expect(cellRequestParams(getSpy).map((p) => p.get('tag_sdg'))).toContain(SDG16_SENT)
      );
      const sent = cellRequestParams(getSpy).map((p) => p.getAll('tag_sdg'));
      expect(sent).toContainEqual([SDG16_SENT]);
      expect(sent).toContainEqual([SDG1_LABEL]);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('side-panel values with commas are sent escaped and kept in the link', async () => {
    window.history.replaceState(null, '', '/heatmap');
    const { getSpy, postSpy } = mockRequests();
    try {
      render(<HeatmapTabContent {...baseProps} facets={commaFacets()} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      openCountryFilter();
      fireEvent.click(screen.getByLabelText(/Congo, Dem\. Rep\./));
      fireEvent.click(screen.getByLabelText(/Kenya/));

      fireEvent.click(screen.getByRole('button', { name: GENERATE_HEATMAP }));
      await waitFor(() => expect(cellRequestParams(getSpy).length).toBeGreaterThan(0));
      for (const params of cellRequestParams(getSpy)) {
        expect(splitFilterValues(params.get('country')).sort()).toEqual([CONGO, 'Kenya']);
        expect(params.get('country')).toContain('Congo\\, Dem. Rep.');
      }
      const linkCountry = new URLSearchParams(window.location.search).get('country');
      expect(splitFilterValues(linkCountry).sort()).toEqual([CONGO, 'Kenya']);
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });

  test('a shared link with an escaped value restores that selection', async () => {
    window.history.replaceState(
      null,
      '',
      `/heatmap?country=${encodeURIComponent('Congo\\, Dem. Rep.')}`
    );
    const { getSpy, postSpy } = mockRequests();
    try {
      render(<HeatmapTabContent {...baseProps} facets={commaFacets()} />);
      await waitFor(() => expect(screen.getByText('2024')).toBeInTheDocument());
      openCountryFilter();
      await waitFor(() =>
        expect(
          (screen.getByRole('checkbox', { name: /Congo, Dem\. Rep\./ }) as HTMLInputElement).checked
        ).toBe(true)
      );
      expect((screen.getByRole('checkbox', { name: /Kenya/ }) as HTMLInputElement).checked).toBe(false);
      // One chip for the whole name, not one per comma-separated piece.
      expect(screen.getAllByRole('button', { name: /^Remove .* filter$/ })).toHaveLength(1);
      expect(screen.getByRole('button', { name: `Remove ${CONGO} filter` })).toBeInTheDocument();
    } finally {
      getSpy.mockRestore();
      postSpy.mockRestore();
    }
  });
});
