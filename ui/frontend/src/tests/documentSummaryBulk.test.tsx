import type { Mock } from 'vitest';
import React from 'react';
import axios from 'axios';
import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { BulkSummaryModal } from '../components/documents/summary/BulkSummaryModal';
import { ReprocessSummaryChoice } from '../components/documents/summary/ReprocessSummaryChoice';
import { SummaryBulkBar } from '../components/documents/summary/SummaryBulkBar';
import { useDocumentSelection } from '../components/documents/summary/useDocumentSelection';
import type { SummaryAdmin } from '../components/documents/summary/useSummaryAdmin';
import { reprocessDocument } from '../components/documents/documentsActions';
import {
  generateDocumentSummary,
  saveDocumentSummary,
} from '../components/documents/summary/documentSummaryApi';

vi.mock('../config', () => ({ __esModule: true, default: '/api', API_KEY: undefined, USER_MODULE: true }));
vi.mock('axios', () => ({ __esModule: true, default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }));
vi.mock('../components/documents/summary/documentSummaryApi', async () => {
  const actual = await vi.importActual('../components/documents/summary/documentSummaryApi');
  return { ...actual, generateDocumentSummary: vi.fn(), saveDocumentSummary: vi.fn() };
});

const KENYA_SCHOOL_MEALS = 'Kenya school meals';
const CASH_TRANSFERS_REVIEW = 'Cash transfers review';
const NUTRITION_IN_SCHOOLS = 'Nutrition in schools';

const DOCS = [
  { id: 'd1', title: KENYA_SCHOOL_MEALS },
  { id: 'd2', title: CASH_TRANSFERS_REVIEW },
  { id: 'd3', title: NUTRITION_IN_SCHOOLS },
];
const START = 'Regenerate and save';

const makeAdmin = (): SummaryAdmin => ({
  dataSource: 'wfp',
  defaults: { mode: 'single_prompt', sectionTypes: ['findings'], prompt: 'Team prompt' },
  allSectionTypes: ['executive_summary', 'findings'],
  model: { model: 'gemini-2.5-flash', max_tokens: 2000, temperature: 0.2, chunk_overlap: 800, chunk_tokens_ratio: 0.5 },
  onSaved: vi.fn(),
});

const itemFor = (title: string) => screen.getByText(title).closest('li') as HTMLElement;

describe('Bulk regenerate', () => {
  test('generates and saves each document, and lists failures without stopping', async () => {
    const admin = makeAdmin();
    (generateDocumentSummary as Mock).mockImplementation(async ({ docId }) => {
      if (docId === 'd2') throw new Error('Single prompt is not available for this data source');
      return { summary: `Summary of ${docId}`, mode: 'single_prompt', method: 'ui_single_prompt', calls: 1 };
    });
    (saveDocumentSummary as Mock).mockImplementation(async (_ds, docId, summary, method) => ({
      doc_id: docId,
      full_summary: summary,
      summarization_method: method,
    }));
    const onFinished = vi.fn();
    render(<BulkSummaryModal isOpen onClose={vi.fn()} admin={admin} documents={DOCS} onFinished={onFinished} />);

    expect(screen.getByRole('heading', { name: 'Regenerate 3 summaries' })).toBeInTheDocument();
    expect(screen.getByLabelText(/Single prompt/)).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: START }));

    await waitFor(() => expect(within(itemFor(NUTRITION_IN_SCHOOLS)).getByText('Saved')).toBeInTheDocument());
    expect(within(itemFor(KENYA_SCHOOL_MEALS)).getByText('Saved')).toBeInTheDocument();
    expect(
      within(itemFor(CASH_TRANSFERS_REVIEW)).getByText(
        'Failed: Single prompt is not available for this data source',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/2 saved · 1 failed · 0 to go/)).toBeInTheDocument();
    expect(saveDocumentSummary).toHaveBeenCalledWith('wfp', 'd1', 'Summary of d1', 'ui_single_prompt');
    expect(saveDocumentSummary).not.toHaveBeenCalledWith('wfp', 'd2', expect.anything(), expect.anything());
    expect(admin.onSaved).toHaveBeenCalledTimes(2);
    const settings = (generateDocumentSummary as Mock).mock.calls[0][0].settings;
    expect(settings).toEqual({ mode: 'single_prompt', sectionTypes: ['findings'], prompt: 'Team prompt' });

    fireEvent.click(screen.getByText('Close'));
    expect(onFinished).toHaveBeenCalled();
  });

  test('queues the documents one at a time, and Stop leaves the rest unchanged', async () => {
    const pending: Array<{ signal: AbortSignal; reject: (e: Error) => void }> = [];
    (generateDocumentSummary as Mock).mockImplementation(
      ({ signal }) =>
        new Promise((_resolve, reject) => {
          pending.push({ signal, reject });
          signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
        }),
    );
    render(<BulkSummaryModal isOpen onClose={vi.fn()} admin={makeAdmin()} documents={DOCS} />);

    fireEvent.click(screen.getByRole('button', { name: START }));
    await waitFor(() => expect(pending).toHaveLength(1));
    expect(within(itemFor(KENYA_SCHOOL_MEALS)).getByText(/Starting/)).toBeInTheDocument();
    expect(within(itemFor(CASH_TRANSFERS_REVIEW)).getByText('Waiting')).toBeInTheDocument();
    expect(within(itemFor(NUTRITION_IN_SCHOOLS)).getByText('Waiting')).toBeInTheDocument();

    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Stop' })));

    await waitFor(() => expect(screen.getByText(/0 saved · 0 failed · 0 to go · 3 not changed/)).toBeInTheDocument());
    expect(pending.every((p) => p.signal.aborted)).toBe(true);
    expect(generateDocumentSummary).toHaveBeenCalledTimes(1);
    expect(saveDocumentSummary).not.toHaveBeenCalled();
  });

  test('the next document starts only when the previous one is saved', async () => {
    const order: string[] = [];
    (generateDocumentSummary as Mock).mockImplementation(async ({ docId }) => {
      order.push(`generate ${docId}`);
      return { summary: `Summary of ${docId}`, mode: 'map_reduce', method: 'ui_map_reduce', calls: 1 };
    });
    (saveDocumentSummary as Mock).mockImplementation(async (_ds, docId) => {
      order.push(`save ${docId}`);
      return { doc_id: docId };
    });
    render(<BulkSummaryModal isOpen onClose={vi.fn()} admin={makeAdmin()} documents={DOCS} />);
    fireEvent.click(screen.getByRole('button', { name: START }));
    await waitFor(() => expect(screen.getByText(/3 saved/)).toBeInTheDocument());
    expect(order).toEqual(['generate d1', 'save d1', 'generate d2', 'save d2', 'generate d3', 'save d3']);
  });
});

describe('Selecting documents', () => {
  test('selection is kept across pages and the bar starts the run', () => {
    const { result } = renderHook(() => useDocumentSelection());
    act(() => result.current.setPage([{ doc_id: 'd1', title: 'A' }, { doc_id: 'd2', title: 'B' }], true));
    act(() => result.current.toggle({ doc_id: 'd9', title: 'On page 2' }));
    act(() => result.current.toggle({ doc_id: 'd1', title: 'A' }));
    expect(result.current.documents).toEqual([
      { id: 'd2', title: 'B' },
      { id: 'd9', title: 'On page 2' },
    ]);

    const onRegenerate = vi.fn();
    render(
      <SummaryBulkBar
        selection={result.current}
        pageDocuments={[{ doc_id: 'd1', title: 'A' }, { doc_id: 'd2', title: 'B' }]}
        onRegenerate={onRegenerate}
      />,
    );
    expect(screen.getByText('2 selected')).toBeInTheDocument();
    expect(screen.getByLabelText('Select all on this page')).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate summaries (2)' }));
    expect(onRegenerate).toHaveBeenCalled();
  });
});

describe('Reprocessing a document whose summary was set in the app', () => {
  test('offers to keep or replace the summary, or cancel', () => {
    const onChoose = vi.fn();
    render(
      <ReprocessSummaryChoice
        doc={{ title: KENYA_SCHOOL_MEALS, summary_updated_by: 'admin@example.org' }}
        onChoose={onChoose}
      />,
    );
    expect(screen.getByText(/written or edited in the app by admin@example.org/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reprocess and keep the summary' }));
    fireEvent.click(screen.getByRole('button', { name: 'Reprocess and replace the summary' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onChoose.mock.calls).toEqual([[false], [true], [null]]);
  });

  test('the reprocess request asks to replace the summary only when chosen', async () => {
    (axios.post as Mock).mockResolvedValue({ data: {} });
    const args = { doc: { id: 'd1' }, dataSource: 'wfp', reprocessingDocId: null, setReprocessingDocId: vi.fn(), onRefresh: vi.fn() };

    await reprocessDocument({ ...args, replaceSummary: true });
    await reprocessDocument(args);

    expect((axios.post as Mock).mock.calls.map((c) => c[0])).toEqual([
      '/api/documents/d1/reprocess?data_source=wfp&replace_summary=true',
      '/api/documents/d1/reprocess?data_source=wfp',
    ]);
  });

  test('a refused reprocess shows the API message and clears the busy state', async () => {
    const detail = "The processing queue can't be reached, so the document was not queued.";
    (axios.post as Mock).mockRejectedValue({ response: { status: 503, data: { detail } } });
    const alert = vi.spyOn(window, 'alert').mockImplementation(() => undefined);
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const setReprocessingDocId = vi.fn();
    const onRefresh = vi.fn();

    await reprocessDocument({ doc: { id: 'd1' }, dataSource: 'wfp', reprocessingDocId: null, setReprocessingDocId, onRefresh });

    expect(alert).toHaveBeenCalledWith(detail);
    expect(onRefresh).not.toHaveBeenCalled();
    expect(setReprocessingDocId.mock.calls).toEqual([['d1'], [null]]);
  });
});
