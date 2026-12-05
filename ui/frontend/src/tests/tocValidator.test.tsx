import React from 'react';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import type { TocValidationResult } from '../types/api';

vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  USER_MODULE: true,
  USER_FEEDBACK: false,
}));

// The reused document modals pull heavy deps; the validator only needs to know
// it hands them the right document.
vi.mock('../components/documents/MetadataModal', () => ({
  __esModule: true,
  MetadataModal: ({ isOpen, metadataDoc }: any) =>
    isOpen ? <div data-testid="metadata-modal">{metadataDoc?.map_title}</div> : null,
}));

vi.mock('../components/TocModal', () => ({
  __esModule: true,
  default: ({ isOpen, docId, tocApproved, onTocApprovedChange }: any) =>
    isOpen ? (
      <div data-testid="toc-modal">
        <span>{docId}</span>
        <span data-testid="toc-modal-approved">{String(Boolean(tocApproved))}</span>
        <button onClick={() => onTocApprovedChange(!tocApproved)}>toggle-approve</button>
      </div>
    ) : null,
}));

const mockGet = vi.fn();
const mockPost = vi.fn();
vi.mock('axios', () => ({
  __esModule: true,
  default: {
    get: (...args: any[]) => mockGet(...args),
    post: (...args: any[]) => mockPost(...args),
  },
}));

import TocValidationResultCell from '../components/admin/TocValidationResultCell';
import TocValidatorManager from '../components/admin/TocValidatorManager';

const ZAMBIA_COUNTRY_PROGRAMME = 'Zambia Country Programme';
const YEMEN_EMERGENCY_RESPONSE = 'Yemen Emergency Response';
const NOT_TESTED = 'Not tested';
const HUMAN_APPROVED = 'Human-approved';
const TOC_VALIDATOR_RESULTS = '/toc-validator/results';
const FILTER_STATUS = 'Filter status';
const DRAFT_REPORT = 'Draft Report';

const DOCS = [
  { doc_id: 'd1', map_title: ZAMBIA_COUNTRY_PROGRAMME, organization: 'WFP', status: 'indexed', toc: 'x' },
  { doc_id: 'd2', map_title: YEMEN_EMERGENCY_RESPONSE, organization: 'WFP', status: 'indexed' },
];

const failResult: TocValidationResult = {
  doc_id: 'd1',
  status: 'fail',
  range_start: 14,
  range_end: 56,
  sections_in_range: 17,
  num_excluded: 13,
  excluded_section_types: ['annexes', 'introduction'],
  excluded_sections: [{ title: 'Recommendations', label: 'annexes', page: 50 }],
  reasons: [],
  validated_at: '2026-07-20T10:00:00Z',
  validated_by: 'admin@example.org',
};

const renderCell = (result?: TocValidationResult, changed?: boolean, approved?: boolean) =>
  render(
    <table>
      <tbody>
        <tr>
          <TocValidationResultCell result={result} changed={changed} approved={approved} />
        </tr>
      </tbody>
    </table>
  );

describe('TocValidationResultCell', () => {
  test('shows Not tested when there is no result', () => {
    renderCell(undefined);
    expect(screen.getByText(NOT_TESTED)).toBeInTheDocument();
  });

  test('shows fail status with excluded section types', () => {
    renderCell(failResult);
    expect(screen.getByText('Fail')).toBeInTheDocument();
    expect(screen.getByText(/13 excluded sections/)).toBeInTheDocument();
    expect(screen.getByText(/annexes, introduction/)).toBeInTheDocument();
  });

  test('shows pass status with in-range section count', () => {
    renderCell({ ...failResult, status: 'pass', num_excluded: 0, excluded_section_types: [] });
    expect(screen.getByText('Pass')).toBeInTheDocument();
    expect(screen.getByText(/17 sections in range, all included/)).toBeInTheDocument();
  });

  test('shows readable reason when skipped', () => {
    renderCell({ ...failResult, status: 'skipped', reasons: ['missing_metadata_range'] });
    expect(screen.getByText('Skipped')).toBeInTheDocument();
    expect(screen.getByText(/no body page range in metadata/)).toBeInTheDocument();
  });

  test('shows updated badge when result changed in the last run', () => {
    renderCell(failResult, true);
    expect(screen.getByText('updated')).toBeInTheDocument();
  });

  test('shows the human-approved badge alongside the verdict when approved', () => {
    renderCell(failResult, false, true);
    expect(screen.getByText('Fail')).toBeInTheDocument();
    expect(screen.getByText(HUMAN_APPROVED)).toBeInTheDocument();
  });

  test('shows the human-approved badge even when the document is not tested', () => {
    renderCell(undefined, false, true);
    expect(screen.getByText(NOT_TESTED)).toBeInTheDocument();
    expect(screen.getByText(HUMAN_APPROVED)).toBeInTheDocument();
  });

  test('omits the human-approved badge when the document is not approved', () => {
    renderCell(failResult, false, false);
    expect(screen.queryByText(HUMAN_APPROVED)).not.toBeInTheDocument();
  });
});

describe('TocValidatorManager', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockPost.mockReset();
    mockGet.mockImplementation((url: string) => {
      if (url.includes(TOC_VALIDATOR_RESULTS)) {
        return Promise.resolve({ data: { results: {} } });
      }
      if (url.includes('/documents')) {
        return Promise.resolve({
          data: { documents: DOCS, total: 2, total_pages: 1 },
        });
      }
      return Promise.resolve({ data: {} });
    });
  });

  test('lists documents with a not-tested verdict initially', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    expect(await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME)).toBeInTheDocument();
    expect(screen.getByText(YEMEN_EMERGENCY_RESPONSE)).toBeInTheDocument();
    expect(screen.getAllByText(NOT_TESTED)).toHaveLength(2);
  });

  test('shows previously stored results on load', async () => {
    mockGet.mockImplementation((url: string) => {
      if (url.includes(TOC_VALIDATOR_RESULTS)) {
        return Promise.resolve({ data: { results: { d1: failResult } } });
      }
      return Promise.resolve({ data: { documents: DOCS, total: 2, total_pages: 1 } });
    });
    render(<TocValidatorManager dataSource="wfp" />);
    expect(await screen.findByText('Fail')).toBeInTheDocument();
    expect(screen.getAllByText(NOT_TESTED)).toHaveLength(1);
  });

  test('run button is disabled until documents are selected', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);
    expect(screen.getByRole('button', { name: /Run validation \(0\)/ })).toBeDisabled();
  });

  test('selecting a document and running validation shows the new verdict', async () => {
    mockPost.mockResolvedValue({ data: { results: [failResult] } });
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);

    fireEvent.click(screen.getByLabelText('Select Zambia Country Programme'));
    const runButton = screen.getByRole('button', { name: /Run validation \(1\)/ });
    expect(runButton).toBeEnabled();
    fireEvent.click(runButton);

    await waitFor(() => expect(screen.getByText('Fail')).toBeInTheDocument());
    expect(mockPost).toHaveBeenCalledWith('/api/toc-validator/run', {
      data_source: 'wfp',
      doc_ids: ['d1'],
    });
    // Newly added result is highlighted as changed.
    expect(screen.getByText('updated')).toBeInTheDocument();
  });

  test('select-all-on-page checkbox selects every row', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);
    fireEvent.click(screen.getByLabelText('Select all documents on this page'));
    expect(screen.getByRole('button', { name: /Run validation \(2\)/ })).toBeEnabled();
  });

  test('renames the verdict column to Table of Contents review', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);
    expect(screen.getByText('Table of Contents review')).toBeInTheDocument();
    expect(screen.queryByText('Validation')).not.toBeInTheDocument();
  });

  test('every filterable column header exposes a filter button', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);
    [
      'Filter title',
      'Filter organization',
      FILTER_STATUS,
      'Filter table of contents review',
    ].forEach((label) => {
      expect(screen.getByLabelText(label)).toBeInTheDocument();
    });
  });

  test('a status column filter narrows the visible rows', async () => {
    mockGet.mockImplementation((url: string) => {
      if (url.includes(TOC_VALIDATOR_RESULTS)) {
        return Promise.resolve({ data: { results: {} } });
      }
      return Promise.resolve({
        data: {
          documents: [
            ...DOCS,
            { doc_id: 'd3', map_title: DRAFT_REPORT, organization: 'WFP', status: 'parsed' },
          ],
          total_pages: 1,
        },
      });
    });
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(DRAFT_REPORT);

    // Open the Status filter popover, select only "parsed", and apply.
    fireEvent.click(screen.getByLabelText(FILTER_STATUS));
    const popover = screen.getByText(FILTER_STATUS).closest('.filter-popover') as HTMLElement;
    fireEvent.click(within(popover).getByText('parsed'));
    fireEvent.click(within(popover).getByRole('button', { name: /^Apply/ }));

    expect(screen.getByText(DRAFT_REPORT)).toBeInTheDocument();
    expect(screen.queryByText(ZAMBIA_COUNTRY_PROGRAMME)).not.toBeInTheDocument();
  });

  test('an organization filter on a name with a comma keeps that name whole', async () => {
    const commaOrg = 'Office of Evaluation, WFP';
    const commaOrgTitle = 'Joint Evaluation';
    const orgFilterLabel = 'Filter organization';
    const openOrgFilter = () => {
      fireEvent.click(screen.getByLabelText(orgFilterLabel));
      return screen.getByText(orgFilterLabel).closest('.filter-popover') as HTMLElement;
    };
    mockGet.mockImplementation((url: string) => {
      if (url.includes('/toc-validator/results')) {
        return Promise.resolve({ data: { results: {} } });
      }
      return Promise.resolve({
        data: {
          documents: [
            ...DOCS,
            { doc_id: 'd3', map_title: commaOrgTitle, organization: commaOrg, status: 'indexed' },
          ],
          total_pages: 1,
        },
      });
    });
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(commaOrgTitle);

    let popover = openOrgFilter();
    fireEvent.click(within(popover).getByRole('checkbox', { name: commaOrg }));
    fireEvent.click(within(popover).getByRole('button', { name: /^Apply \(1\)/ }));

    expect(screen.getByText(commaOrgTitle)).toBeInTheDocument();
    expect(screen.queryByText('Yemen Emergency Response')).not.toBeInTheDocument();

    // Reopening the filter shows the one whole name still ticked.
    popover = openOrgFilter();
    expect(within(popover).getByRole('checkbox', { name: commaOrg })).toBeChecked();
    expect(within(popover).getByRole('checkbox', { name: 'WFP' })).not.toBeChecked();
    expect(within(popover).getByRole('button', { name: /^Apply \(1\)/ })).toBeInTheDocument();
  });

  test('opens the metadata modal from the row link', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    const row = (await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME)).closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByText('Metadata'));
    expect(await screen.findByTestId('metadata-modal')).toHaveTextContent(
      ZAMBIA_COUNTRY_PROGRAMME
    );
  });

  test('opens the contents modal only when the document has a TOC', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    const withToc = (await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME)).closest(
      'tr'
    ) as HTMLElement;
    const withoutToc = screen.getByText(YEMEN_EMERGENCY_RESPONSE).closest('tr') as HTMLElement;

    expect(within(withoutToc).queryByText('Contents')).not.toBeInTheDocument();
    fireEvent.click(within(withToc).getByText('Contents'));
    expect(await screen.findByTestId('toc-modal')).toHaveTextContent('d1');
  });

  test('marks rows a human has approved with the approved badge', async () => {
    mockGet.mockImplementation((url: string) => {
      if (url.includes(TOC_VALIDATOR_RESULTS)) {
        return Promise.resolve({ data: { results: {} } });
      }
      if (url.includes('/documents')) {
        return Promise.resolve({
          data: {
            documents: [
              { ...DOCS[0], toc_approved: true },
              DOCS[1],
            ],
            total_pages: 1,
          },
        });
      }
      return Promise.resolve({ data: {} });
    });
    render(<TocValidatorManager dataSource="wfp" />);
    const approvedRow = (await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME)).closest(
      'tr'
    ) as HTMLElement;
    const plainRow = screen.getByText(YEMEN_EMERGENCY_RESPONSE).closest('tr') as HTMLElement;
    expect(within(approvedRow).getByText(HUMAN_APPROVED)).toBeInTheDocument();
    expect(within(plainRow).queryByText(HUMAN_APPROVED)).not.toBeInTheDocument();
  });

  test('approving from the contents modal marks the row approved live', async () => {
    render(<TocValidatorManager dataSource="wfp" />);
    const row = (await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME)).closest('tr') as HTMLElement;
    expect(within(row).queryByText(HUMAN_APPROVED)).not.toBeInTheDocument();

    fireEvent.click(within(row).getByText('Contents'));
    fireEvent.click(await screen.findByText('toggle-approve'));

    await waitFor(() =>
      expect(within(row).getByText(HUMAN_APPROVED)).toBeInTheDocument()
    );
  });

  test('shows an error when the validation run fails', async () => {
    mockPost.mockRejectedValue(new Error('boom'));
    render(<TocValidatorManager dataSource="wfp" />);
    await screen.findByText(ZAMBIA_COUNTRY_PROGRAMME);
    fireEvent.click(screen.getByLabelText('Select Zambia Country Programme'));
    fireEvent.click(screen.getByRole('button', { name: /Run validation \(1\)/ }));
    expect(await screen.findByText('Validation run failed.')).toBeInTheDocument();
  });
});
