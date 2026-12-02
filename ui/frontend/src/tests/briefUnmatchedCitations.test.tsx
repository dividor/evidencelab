import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { CitedMarkdown } from '../components/citations/CitedContent';
import { UnresolvedCitationsWarning } from '../components/brief/BriefDocument';
import { MissingCitationDialog } from '../components/brief/MissingCitationDialog';
import type { SectionRunDetail } from '../components/brief/briefTypes';
import { SourceReference } from '../types/api';

const source: SourceReference = {
  chunkId: 'c7',
  docId: 'd7',
  title: 'Doc Seven',
  text: 'Teachers were trained.',
  score: 0.5,
  page: 3,
  index: 7,
  headings: [],
};

const SECTION_TEXT =
  'Teachers were trained [7][?143]. Committees met [1][?163]. Curricula changed [7][?143].';

const missing = [{ n: 143, reason: 'no-source' as const }];
const run: SectionRunDetail = {
  id: 'r2', sectionId: 's1', mode: 'generate', at: 1, status: 'current',
  sourcesRetained: 'exact', unresolved: missing, mapping: { 7: 'source-2' },
  sourceCount: 2, citedCount: 1, rejected: [], content: '', displayNumbers: { 7: 42 },
  sources: [source, { ...source, index: 20, chunkId: 'c2', title: 'Community work', text: 'An unquoted passage on funding.' }],
};

beforeAll(() => {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value(this: HTMLDialogElement) { this.open = true; } },
    close: { configurable: true, value(this: HTMLDialogElement) { this.open = false; } },
  });
});

test('both red pills open the inspector and the warning has no original-output link', () => {
  const inspect = jest.fn();
  render(<>
    <UnresolvedCitationsWarning unresolved={missing} onInspect={inspect} />
    <CitedMarkdown content={SECTION_TEXT} sources={[source]} onUnmatchedClick={inspect} />
  </>);
  const pills = screen.getAllByRole('button', { name: 'Inspect citation 143' });
  expect(pills).toHaveLength(3);
  pills.forEach(pill => fireEvent.click(pill));
  expect(inspect.mock.calls).toEqual([[143], [143], [143]]);
  expect(screen.queryByText(/original output/i)).toBeNull();
  expect(screen.getByText('1 citation has no source')).toBeVisible();
});

test('the dialog shows each cited claim and searches all saved results by text or number', () => {
  const close = jest.fn();
  render(<MissingCitationDialog number={143} content={SECTION_TEXT} detail={run} loadFailed={false} onClose={close} />);
  expect(screen.getByRole('dialog', { name: 'Citation 143' })).toBeVisible();
  expect(screen.getByText('Teachers were trained.', { selector: 'blockquote.claim-verbatim > q' })).toBeVisible();
  expect(screen.getByText('Curricula changed.', { selector: 'blockquote.claim-verbatim > q' })).toBeVisible();
  expect(screen.queryByText('Committees met.')).toBeNull();
  expect(screen.getByText('Original: 7 · Final: 42')).toBeVisible();
  expect(screen.getByText('Original: 20 · Final: Unassigned')).toBeVisible();
  const search = screen.getByRole('searchbox', { name: 'Search original results' });
  for (const query of ['FUNDING', 'Community', '20']) {
    fireEvent.change(search, { target: { value: query } });
    expect(screen.getByRole('heading', { name: /Community work/ })).toBeVisible();
    expect(screen.queryByText(/Doc Seven/)).toBeNull();
  }
  fireEvent.change(search, { target: { value: '42' } });
  expect(screen.getByText(/Doc Seven/)).toBeVisible();
  fireEvent.change(search, { target: { value: 'nothing here' } });
  expect(screen.getByText('No saved result matches your search.')).toBeVisible();
  fireEvent.change(search, { target: { value: '' } });
  expect(screen.getByText('2 of 2 results')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  expect(close).toHaveBeenCalled();
});

test('search opens matching passages, marks every literal hit and resets when cleared', () => {
  const detail = { ...run, sources: [{ ...source, title: 'Plan [A]', text: 'First [a], then [A].', headings: ['Appendix [A]'] }] };
  render(<MissingCitationDialog number={143} content={SECTION_TEXT} detail={detail} loadFailed={false} onClose={jest.fn()} />);
  const search = screen.getByRole('searchbox');
  const result = screen.getByRole('article');
  expect(result.querySelector('details')).not.toHaveAttribute('open');
  fireEvent.change(search, { target: { value: ' [a] ' } });
  expect(result.querySelector('details')).toHaveAttribute('open');
  expect(Array.from(result.querySelectorAll('mark'), hit => hit.textContent)).toEqual(['[A]', '[A]', '[a]', '[A]']);
  fireEvent.change(search, { target: { value: '42' } });
  expect(result.querySelector('details')).toHaveAttribute('open');
  expect(screen.getByText('42', { selector: 'mark' })).toBeVisible();
  fireEvent.change(search, { target: { value: '' } });
  expect(result.querySelector('details')).not.toHaveAttribute('open');
  expect(result.querySelector('mark')).toBeNull();
});

test('shows the claim even when the saved results cannot be loaded', () => {
  render(<MissingCitationDialog number={143} content="* **Training improved.** [7][?143] Attendance fell."
    detail={null} loadFailed onClose={jest.fn()} />);
  expect(screen.getByText('Training improved.')).toBeVisible();
  expect(screen.getByRole('alert')).toHaveTextContent('original results are unavailable');
});

test('no warning when all citations have sources, and standalone markdown still labels missing sources', () => {
  const { container, rerender } = render(<UnresolvedCitationsWarning unresolved={[]} onInspect={jest.fn()} />);
  expect(container).toBeEmptyDOMElement();
  rerender(<CitedMarkdown content={SECTION_TEXT} sources={[source]} />);
  expect(container.querySelector('.citation-unmatched')).toHaveTextContent('143 (no source)');
  expect(container.querySelector('.ai-summary-citation')).toHaveTextContent('7');
});
