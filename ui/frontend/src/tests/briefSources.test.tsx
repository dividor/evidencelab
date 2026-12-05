import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import { BriefSourcesDialog } from '../components/brief/BriefSourcesDialog';
import { BriefSourcesLine } from '../components/brief/BriefSourcesControls';
import {
  EMPTY_SELECTION,
  fetchSourceFacets,
  selectionFromSearch,
  toSelection,
  toSourceFilters,
  withoutField,
} from '../components/brief/briefSources';
import { BriefNewModal, BriefRegenAllModal } from '../components/brief/BriefCentralModals';
import type { BriefSearchSettingsValues, BriefSourceFilterInfo } from '../components/brief/briefTypes';

// What the dialog, its buttons and the Benin filter are called on screen.
const FILTERS_DIALOG = 'Filters and settings for this brief';
const APPLY = 'Apply';
const EDIT_FILTERS = 'Edit filters';
const BENIN_LABEL = 'Country: Benin';
const ALL_MATCH = '333 of 333 reports match';
const SEARCH_TAB = 'Search settings';
const YEAR_FIELD = 'Year Published';
const RERANKER_ON = 'Reranker: on';

vi.mock('axios');
const mockedAxios = axios as Mocked<typeof axios>;

vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
}));

const facets = (matching: number) => ({
  facets: {
    country: [
      { value: 'Benin', count: 14 },
      { value: 'Niger', count: 11 },
    ],
    published_year: [
      { value: '2022', count: 30 },
      { value: '2023', count: 40 },
    ],
    title: [],
  },
  filter_fields: { title: 'Document Title', published_year: YEAR_FIELD, country: 'Country' },
  range_fields: {},
  matching_documents: matching,
  total_documents: 333,
});

const serveFacets = () =>
  mockedAxios.get.mockImplementation(async (url: string) => ({
    data: facets(url.includes('country=Benin') ? 14 : 333),
  }));

const BENIN = { version: 1 as const, values: { country: ['Benin'] }, ranges: {} };

describe('brief sources: saved shape', () => {
  test('toSourceFilters keeps ticked values and filled ranges only', () => {
    expect(toSourceFilters(EMPTY_SELECTION)).toBeNull();
    expect(
      toSourceFilters({
        selected: { country: ['Benin'], organization: [] },
        ranges: { src_budget: { min: '5', max: '' }, src_other: { min: '', max: '' } },
      }),
    ).toEqual({ version: 1, values: { country: ['Benin'] }, ranges: { src_budget: { min: 5, max: null } } });
  });

  test('toSelection turns saved sources back into panel state', () => {
    expect(toSelection({ version: 1, values: { country: ['Benin'] }, ranges: { src_b: { min: 2, max: null } } }))
      .toEqual({ selected: { country: ['Benin'] }, ranges: { src_b: { min: '2', max: '' } } });
    expect(toSelection(null)).toEqual(EMPTY_SELECTION);
  });

  test('withoutField drops one field, and the whole thing when it was the last', () => {
    const two = { version: 1 as const, values: { country: ['Benin'], region: ['West'] }, ranges: {} };
    expect(withoutField(two, 'region')).toEqual(BENIN);
    expect(withoutField(BENIN, 'country')).toBeNull();
  });

  test('selectionFromSearch leaves out the title search and empty fields', () => {
    expect(
      selectionFromSearch({ title: ['benin'], country: ['Benin'], organization: [] }, { src_b: { min: '', max: '' } }),
    ).toEqual({ selected: { country: ['Benin'] }, ranges: {} });
  });

  test('fetchSourceFacets asks for the count with the ticked values', async () => {
    serveFacets();
    await fetchSourceFacets('wfp', { selected: { country: ['Benin', 'Togo'] }, ranges: {} });
    const url = mockedAxios.get.mock.calls[0][0] as string;
    expect(url).toContain('country=Benin%2CTogo');
    expect(url).toContain('data_source=wfp');
    expect(url).toContain('count_documents=true');
  });

  test('fetchSourceFacets when a ticked value has a comma then sends it whole', async () => {
    serveFacets();
    await fetchSourceFacets('wfp', {
      selected: { country: ['Congo, Dem. Rep.', 'Benin'] },
      ranges: {},
    });
    const url = mockedAxios.get.mock.calls[0][0] as string;
    const params = new URL(url, 'http://localhost').searchParams;
    // The comma inside the name is escaped as \, so the API reads two countries.
    expect(params.get('country')).toBe('Congo\\, Dem. Rep.,Benin');
  });
});

// Settings as a WFP group starts them: the reranker off, wide search on.
const SETTINGS: BriefSearchSettingsValues = {
  denseWeight: 0.8,
  keywordBoostShortQueries: true,
  rerank: false,
  recencyBoost: false,
  recencyWeight: 0.15,
  recencyScaleDays: 365,
  fieldBoost: true,
  fieldBoostFields: { country: 1, organization: 0.5 },
  wideSearch: true,
  wideGroupSize: 10,
  wideLimit: 20,
  minChunkSize: 100,
  sectionTypes: ['executive_summary', 'findings', 'conclusions'],
};

const info = (over: Partial<BriefSourceFilterInfo> = {}): BriefSourceFilterInfo => ({
  labels: [],
  problems: [],
  otherSources: [],
  searchSettings: SETTINGS,
  settingLabels: [],
  ...over,
});

const openDialog = (onApply = vi.fn(), onClose = vi.fn(), initial = EMPTY_SELECTION) =>
  render(
    <BriefSourcesDialog
      dataSource="wfp"
      initial={initial}
      initialSettings={SETTINGS}
      onApply={onApply}
      onClose={onClose}
    />,
  );

describe('brief filters dialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serveFacets();
  });

  test('lists the library filters except the title search, and counts matching reports', async () => {
    const onApply = vi.fn();
    openDialog(onApply);
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    expect(await within(dialog).findByText(ALL_MATCH)).toBeInTheDocument();
    expect(within(dialog).queryByText('Document Title')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByText('Country'));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Benin/ }));
    expect(await within(dialog).findByText('14 of 333 reports match')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    expect(onApply).toHaveBeenCalledWith(BENIN, [BENIN_LABEL], SETTINGS);
  });

  test('the settings tabs change the search and content settings that are applied', async () => {
    const onApply = vi.fn();
    openDialog(onApply);
    expect(await screen.findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: SEARCH_TAB }));
    expect(screen.getByRole('tab', { name: SEARCH_TAB })).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByRole('checkbox', { name: /Enable Reranker/ }));
    fireEvent.click(screen.getByRole('tab', { name: 'Content settings' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Conclusions' }));
    fireEvent.click(screen.getByRole('button', { name: APPLY }));
    expect(onApply).toHaveBeenCalledWith(null, [], {
      ...SETTINGS,
      rerank: true,
      sectionTypes: ['executive_summary', 'findings'],
    });
  });

  test('Escape closes the dialog without applying', async () => {
    const onApply = vi.fn();
    const onClose = vi.fn();
    openDialog(onApply, onClose);
    expect(await screen.findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onApply).not.toHaveBeenCalled();
  });

  test('Clear all empties the choice, which saves as no filters', async () => {
    const onApply = vi.fn();
    openDialog(onApply, vi.fn(), toSelection(BENIN));
    fireEvent.click(await screen.findByRole('button', { name: 'Clear all' }));
    // Clearing asks for the count again; wait for it before applying.
    expect(await screen.findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: APPLY }));
    expect(onApply).toHaveBeenCalledWith(null, [], SETTINGS);
  });
});

describe('brief filters dialog: several values of one field', () => {
  // The API narrows a field's values to what is ticked: with 2023 ticked it
  // lists only 2023 under Year Published. This fake does the same.
  const YEARS = [
    { value: '2024', count: 42 },
    { value: '2023', count: 50 },
    { value: '2022', count: 30 },
  ];
  const narrowingFacets = (url: string) => {
    const ticked = new URLSearchParams(url.split('?')[1]).get('published_year');
    const years = ticked ? YEARS.filter((y) => ticked.split(',').includes(y.value)) : YEARS;
    return {
      ...facets(years.reduce((sum, y) => sum + y.count, 0)),
      facets: { ...facets(0).facets, published_year: years },
    };
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mockedAxios.get.mockImplementation(async (url: string) => ({ data: narrowingFacets(url) }));
  });

  test('every year stays listed after one is ticked, so several can be chosen, as on Search', async () => {
    const onApply = vi.fn();
    openDialog(onApply);
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    expect(await within(dialog).findByText('122 of 333 reports match')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByText(YEAR_FIELD));

    fireEvent.click(within(dialog).getByRole('checkbox', { name: /2023/ }));
    expect(await within(dialog).findByText('50 of 333 reports match')).toBeInTheDocument();
    // The API's answer for 2023 lists only 2023; the other years must stay.
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /2022/ }));
    expect(await within(dialog).findByText('80 of 333 reports match')).toBeInTheDocument();
    expect(within(dialog).getByRole('checkbox', { name: /2024/ })).not.toBeChecked();

    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    expect(onApply).toHaveBeenCalledWith(
      { version: 1, values: { published_year: ['2023', '2022'] }, ranges: {} },
      ['Year Published: 2023, 2022'],
      SETTINGS,
    );
  });

  test('the lists come from one request with nothing ticked; each tick asks only for the count', async () => {
    openDialog();
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await within(dialog).findByText('122 of 333 reports match');
    fireEvent.click(within(dialog).getByText(YEAR_FIELD));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /2024/ }));
    await within(dialog).findByText('42 of 333 reports match');

    const urls = mockedAxios.get.mock.calls.map(([url]) => url as string);
    const unfiltered = urls.filter((url) => !url.includes('published_year='));
    const ticked = urls.filter((url) => url.includes('published_year=2024'));
    expect(unfiltered.length).toBeGreaterThanOrEqual(1);
    expect(ticked).toHaveLength(1);
  });

  test('a library that cannot be loaded says so, and Apply stays off', async () => {
    mockedAxios.get.mockRejectedValue(new Error('down'));
    openDialog();
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Could not load the filters for this library.',
    );
    expect(within(dialog).getByRole('button', { name: APPLY })).toBeDisabled();
  });
});

describe('brief filters on the brief page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serveFacets();
  });

  test('shows the filters and changed settings, and opens the dialog to edit them', async () => {
    const onFiltersChange = vi.fn();
    const onSettingsChange = vi.fn();
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={BENIN}
        info={info({ labels: [BENIN_LABEL], settingLabels: ['Sections: Findings'] })}
        canEdit
        onFiltersChange={onFiltersChange}
        onSettingsChange={onSettingsChange}
      />,
    );
    const bar = screen.getByRole('button', { name: EDIT_FILTERS });
    expect(bar).toHaveTextContent(BENIN_LABEL);
    expect(bar).toHaveTextContent('Sections: Findings');
    fireEvent.click(bar);
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    // Apply is enabled once the library's filters have loaded.
    await waitFor(() => expect(within(dialog).getByRole('button', { name: APPLY })).toBeEnabled());
    expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked();
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    expect(onFiltersChange).toHaveBeenCalledWith(BENIN);
    expect(onSettingsChange).toHaveBeenCalledWith(SETTINGS);
  });

  test('a field the library dropped is flagged and can be removed', () => {
    const onFiltersChange = vi.fn();
    const filters = { version: 1 as const, values: { country: ['Benin'], region: ['West'] }, ranges: {} };
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={filters}
        info={info({
          labels: [BENIN_LABEL, 'region: West'],
          problems: [{ field: 'region', message: '"region" is no longer a filter in this library.' }],
        })}
        canEdit
        onFiltersChange={onFiltersChange}
        onSettingsChange={vi.fn()}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent("Research can't run until it's fixed.");
    fireEvent.click(screen.getByRole('button', { name: 'Remove “region”' }));
    expect(onFiltersChange).toHaveBeenCalledWith(BENIN);
  });

  test('a brief without filters says it uses all reports; a viewer gets no edit button', () => {
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={null}
        info={info()}
        canEdit={false}
        onFiltersChange={vi.fn()}
        onSettingsChange={vi.fn()}
      />,
    );
    expect(screen.getByText('All reports')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });

  test('until the API has sent the settings there is nothing to edit them from', () => {
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={null}
        info={info({ searchSettings: null })}
        canEdit
        onFiltersChange={vi.fn()}
        onSettingsChange={vi.fn()}
      />,
    );
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });
});

describe('new brief: filters and settings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    serveFacets();
    mockedAxios.post.mockImplementation(async (_url: string, body: unknown) => {
      const { search_settings: settings } = body as { search_settings: BriefSearchSettingsValues };
      return { data: { labels: settings.rerank ? [RERANKER_ON] : [] } };
    });
  });

  const openNewBrief = (onSubmit = vi.fn()) =>
    render(
      <BriefNewModal
        templates={[]}
        voices={[]}
        sourcesDataSource="wfp"
        searchSelection={{ selected: { country: ['Benin'] }, ranges: {} }}
        searchPageSettings={SETTINGS}
        onSubmit={onSubmit}
        onClose={vi.fn()}
      />,
    );

  test('the field starts from the Search page and the choice goes with the new brief', async () => {
    const onSubmit = vi.fn();
    openNewBrief(onSubmit);
    const picker = screen.getByRole('button', { name: EDIT_FILTERS });
    expect(picker).toHaveTextContent('All reports');
    fireEvent.click(screen.getByRole('button', { name: 'Use my current Search filters' }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await waitFor(() => expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked());
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent(BENIN_LABEL);
    fireEvent.change(screen.getByPlaceholderText('Enter your brief title here'), {
      target: { value: 'Benin brief' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Generate outline/ }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ sourceFilters: BENIN, searchSettings: { version: 1, ...SETTINGS } }),
    );
  });

  test('changed settings show in the field in the API words', async () => {
    openNewBrief();
    fireEvent.click(screen.getByRole('button', { name: EDIT_FILTERS }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    expect(await within(dialog).findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('tab', { name: SEARCH_TAB }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Enable Reranker/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent(RERANKER_ON),
    );
    const [url, body] = mockedAxios.post.mock.calls[mockedAxios.post.mock.calls.length - 1];
    expect(url).toBe('/api/briefs/search-settings/describe');
    expect(body).toEqual({ data_source: 'wfp', search_settings: { version: 1, ...SETTINGS, rerank: true } });
  });

  test('when the settings cannot be checked the field says so', async () => {
    mockedAxios.post.mockRejectedValue(new Error('down'));
    openNewBrief();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not check the search settings.');
  });

  test('without a library (a brief kept in this browser) the field is not offered', () => {
    render(<BriefNewModal templates={[]} voices={[]} onSubmit={vi.fn()} onClose={vi.fn()} />);
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });
});

describe('regenerate all sections: filters and settings', () => {
  const REGENERATE = /Regenerate all sections/;

  beforeEach(() => {
    vi.clearAllMocks();
    serveFacets();
    mockedAxios.post.mockImplementation(async (_url: string, body: unknown) => {
      const { search_settings: settings } = body as { search_settings: BriefSearchSettingsValues };
      return { data: { labels: settings.rerank ? [RERANKER_ON] : [] } };
    });
  });

  const openRegenerate = (onSubmit = vi.fn(), over: Partial<React.ComponentProps<typeof BriefRegenAllModal>> = {}) =>
    render(
      <BriefRegenAllModal
        voices={[]}
        briefVoiceId={null}
        instructions=""
        targetWords={null}
        hasSectionVoices={false}
        sourcesDataSource="wfp"
        sourceFilters={BENIN}
        sourceFilterInfo={info({ labels: [BENIN_LABEL] })}
        onSubmit={onSubmit}
        onClose={vi.fn()}
        {...over}
      />,
    );

  test('the dialog shows the brief’s current filters', async () => {
    openRegenerate();
    const picker = screen.getByRole('button', { name: EDIT_FILTERS });
    expect(picker).toHaveTextContent(BENIN_LABEL);
    // Its ids are its own, so the field under the brief’s title keeps its ids.
    expect(picker.getAttribute('aria-describedby')).toBe('bc-regen-filters-label bc-regen-filters-value');
    await waitFor(() => expect(mockedAxios.post).toHaveBeenCalled());
  });

  test('filters changed in the dialog go with the run', async () => {
    const onSubmit = vi.fn();
    openRegenerate(onSubmit);
    fireEvent.click(screen.getByRole('button', { name: EDIT_FILTERS }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await waitFor(() => expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked());
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Benin/ }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Niger/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent('Country: Niger');

    fireEvent.click(screen.getByRole('button', { name: REGENERATE }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceFilters: { version: 1, values: { country: ['Niger'] }, ranges: {} },
        searchSettings: { version: 1, ...SETTINGS },
      }),
    );
  });

  test('changed settings go with the run and show in the field in the API words', async () => {
    const onSubmit = vi.fn();
    openRegenerate(onSubmit);
    fireEvent.click(screen.getByRole('button', { name: EDIT_FILTERS }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await waitFor(() => expect(within(dialog).getByRole('button', { name: APPLY })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole('tab', { name: SEARCH_TAB }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Enable Reranker/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent(RERANKER_ON),
    );

    fireEvent.click(screen.getByRole('button', { name: REGENERATE }));
    expect(onSubmit.mock.calls[0][0].searchSettings).toEqual({ version: 1, ...SETTINGS, rerank: true });
    expect(onSubmit.mock.calls[0][0].sourceFilters).toEqual(BENIN);
  });

  test('a run that leaves the filters alone sends none, so the brief’s stay as they are', () => {
    const onSubmit = vi.fn();
    openRegenerate(onSubmit);
    fireEvent.click(screen.getByRole('button', { name: REGENERATE }));
    const submitted = onSubmit.mock.calls[0][0];
    expect(submitted).not.toHaveProperty('sourceFilters');
    expect(submitted).not.toHaveProperty('searchSettings');
  });

  test('closing the filters dialog without applying changes nothing', async () => {
    const onSubmit = vi.fn();
    openRegenerate(onSubmit);
    fireEvent.click(screen.getByRole('button', { name: EDIT_FILTERS }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await waitFor(() => expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked());
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Benin/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent(BENIN_LABEL);
    fireEvent.click(screen.getByRole('button', { name: REGENERATE }));
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('sourceFilters');
  });

  test('the buttons sit in the dialog’s fixed footer, so the longer form never pushes them off a phone screen', () => {
    openRegenerate();
    const run = screen.getByRole('button', { name: REGENERATE });
    expect(run.closest('.bc-modal-footer')).not.toBeNull();
    expect(run.closest('.bc-modal-body')).toBeNull();
    expect(run.closest('.bc-modal-pinned')).not.toBeNull();
  });

  test('a brief kept in this browser, or one whose settings the API has not sent, gets no field', () => {
    const { unmount } = openRegenerate(vi.fn(), { sourcesDataSource: null });
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
    unmount();
    openRegenerate(vi.fn(), { sourceFilterInfo: info({ searchSettings: null }) });
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });
});
