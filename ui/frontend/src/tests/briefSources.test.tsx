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
import { BriefNewModal } from '../components/brief/BriefCentralModals';

// What the dialog, its buttons and the Benin filter are called on screen.
const FILTERS_DIALOG = 'Filters for this brief';
const APPLY_FILTERS = 'Apply filters';
const EDIT_FILTERS = 'Edit filters';
const BENIN_LABEL = 'Country: Benin';
const ALL_MATCH = '333 of 333 reports match';

jest.mock('axios');
const mockedAxios = axios as jest.Mocked<typeof axios>;

jest.mock('../config', () => ({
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
  filter_fields: { title: 'Document Title', published_year: 'Year Published', country: 'Country' },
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
});

describe('brief filters dialog', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    serveFacets();
  });

  test('lists the library filters except the title search, and counts matching reports', async () => {
    const onApply = jest.fn();
    render(<BriefSourcesDialog dataSource="wfp" initial={EMPTY_SELECTION} onApply={onApply} onClose={jest.fn()} />);
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    expect(await within(dialog).findByText(ALL_MATCH)).toBeInTheDocument();
    expect(within(dialog).queryByText('Document Title')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByText('Country'));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /Benin/ }));
    expect(await within(dialog).findByText('14 of 333 reports match')).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY_FILTERS }));
    expect(onApply).toHaveBeenCalledWith(BENIN, [BENIN_LABEL]);
  });

  test('Escape closes the dialog without applying', async () => {
    const onApply = jest.fn();
    const onClose = jest.fn();
    render(<BriefSourcesDialog dataSource="wfp" initial={EMPTY_SELECTION} onApply={onApply} onClose={onClose} />);
    expect(await screen.findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onApply).not.toHaveBeenCalled();
  });

  test('Clear all empties the choice, which saves as no filters', async () => {
    const onApply = jest.fn();
    render(
      <BriefSourcesDialog dataSource="wfp" initial={toSelection(BENIN)} onApply={onApply} onClose={jest.fn()} />,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Clear all' }));
    // Clearing asks for the count again; wait for it before applying.
    expect(await screen.findByText(ALL_MATCH)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: APPLY_FILTERS }));
    expect(onApply).toHaveBeenCalledWith(null, []);
  });
});

describe('brief filters on the brief page', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    serveFacets();
  });

  test('shows the API labels and opens the dialog to edit them', async () => {
    const onChange = jest.fn();
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={BENIN}
        info={{ labels: [BENIN_LABEL], problems: [], otherSources: [] }}
        canEdit
        onChange={onChange}
      />,
    );
    expect(screen.getByText(BENIN_LABEL)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: EDIT_FILTERS }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    // Apply is enabled once the library's filters have loaded.
    await waitFor(() => expect(within(dialog).getByRole('button', { name: APPLY_FILTERS })).toBeEnabled());
    expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked();
  });

  test('a field the library dropped is flagged and can be removed', () => {
    const onChange = jest.fn();
    const filters = { version: 1 as const, values: { country: ['Benin'], region: ['West'] }, ranges: {} };
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={filters}
        info={{
          labels: [BENIN_LABEL, 'region: West'],
          problems: [{ field: 'region', message: '"region" is no longer a filter in this library.' }],
          otherSources: [],
        }}
        canEdit
        onChange={onChange}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent("Research can't run until it's fixed.");
    fireEvent.click(screen.getByRole('button', { name: 'Remove “region”' }));
    expect(onChange).toHaveBeenCalledWith(BENIN);
  });

  test('a brief without filters says it uses all reports; a viewer gets no edit button', () => {
    render(
      <BriefSourcesLine
        dataSource="wfp"
        filters={null}
        info={{ labels: [], problems: [], otherSources: [] }}
        canEdit={false}
        onChange={jest.fn()}
      />,
    );
    expect(screen.getByText('All reports')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });
});

describe('new brief: filters', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    serveFacets();
  });

  test('the field starts from the Search filters and the choice goes with the new brief', async () => {
    const onSubmit = jest.fn();
    render(
      <BriefNewModal
        templates={[]}
        voices={[]}
        sourcesDataSource="wfp"
        searchSelection={{ selected: { country: ['Benin'] }, ranges: {} }}
        onSubmit={onSubmit}
        onClose={jest.fn()}
      />,
    );
    const picker = screen.getByRole('button', { name: EDIT_FILTERS });
    expect(picker).toHaveTextContent('All reports');
    fireEvent.click(screen.getByRole('button', { name: 'Use my current Search filters' }));
    const dialog = await screen.findByRole('dialog', { name: FILTERS_DIALOG });
    await waitFor(() => expect(within(dialog).getByRole('checkbox', { name: /Benin/ })).toBeChecked());
    fireEvent.click(within(dialog).getByRole('button', { name: APPLY_FILTERS }));
    expect(screen.getByRole('button', { name: EDIT_FILTERS })).toHaveTextContent(BENIN_LABEL);
    fireEvent.change(screen.getByPlaceholderText('Enter your brief title here'), {
      target: { value: 'Benin brief' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Generate outline/ }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ sourceFilters: BENIN }));
  });

  test('without a library (a brief kept in this browser) the field is not offered', () => {
    render(<BriefNewModal templates={[]} voices={[]} onSubmit={jest.fn()} onClose={jest.fn()} />);
    expect(screen.queryByRole('button', { name: EDIT_FILTERS })).not.toBeInTheDocument();
  });
});
