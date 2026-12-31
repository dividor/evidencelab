import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { BriefReferences, REFERENCE_EXCERPTS_LABEL } from '../components/brief/BriefReferences';
import { BriefReference, BriefReferenceGroup } from '../components/brief/briefTypes';
import { SourceReference } from '../types/api';

const MULTIPLE = 'Group by document (multiple per document)';
const SINGLE = 'Group by document (single per document)';
const DOC_ONE = 'Doc One';
const DOC_TWO = 'Doc Two';

const src = (docId: string, title: string, page: number): SourceReference => ({
  chunkId: `${docId}-${page}`,
  docId,
  title,
  text: '',
  score: 0,
  page,
});

// Per-passage numbering: Doc One cited from p.32 and p.56, Doc Two from p.4.
const PER_PASSAGE: BriefReference[] = [
  { n: 1, sourceId: 's1', docId: 'd1', title: DOC_ONE, page: 32, source: src('d1', DOC_ONE, 32), passages: [{ sourceId: 's1', page: 32 }] },
  { n: 2, sourceId: 's2', docId: 'd2', title: DOC_TWO, page: 4, source: src('d2', DOC_TWO, 4), passages: [{ sourceId: 's2', page: 4 }] },
  { n: 3, sourceId: 's3', docId: 'd1', title: DOC_ONE, page: 56, source: src('d1', DOC_ONE, 56), passages: [{ sourceId: 's3', page: 56 }] },
];
// The same list grouped by document, as the API returns it.
const PER_PASSAGE_GROUPS: BriefReferenceGroup[] = [
  { docId: 'd1', title: DOC_ONE, cites: [{ n: 1, page: 32, sourceId: 's1' }, { n: 3, page: 56, sourceId: 's3' }] },
  { docId: 'd2', title: DOC_TWO, cites: [{ n: 2, page: 4, sourceId: 's2' }] },
];

// Per-document numbering: no pages on the references.
const PER_DOCUMENT: BriefReference[] = [
  {
    n: 1,
    sourceId: 's1',
    docId: 'd1',
    title: DOC_ONE,
    page: null,
    source: src('d1', DOC_ONE, 32),
    passages: [{ sourceId: 's1', page: 32 }, { sourceId: 's3', page: 56 }],
  },
  { n: 2, sourceId: 's2', docId: 'd2', title: DOC_TWO, page: null, source: src('d2', DOC_TWO, 4), passages: [{ sourceId: 's2', page: 4 }] },
];

// The brief's section sources: each passage's text and the highlights its
// hover card shows. s3 rides along under s1 as a variant (one number for the
// document), as the API returns it in per-document numbering.
const passage = (sourceId: string, text: string, highlighted: string): SourceReference => ({
  ...src('d', 'Doc', 1),
  sourceId,
  text,
  claimMatches: [{ claim: 'a claim', matches: [{ start: 0, end: highlighted.length, matchedText: highlighted }] }],
});
const SECTIONS = [
  {
    sources: [
      {
        ...passage('s1', '-- Findings > Costs --\nCash was cheaper than food in the south.', 'Cash was cheaper'),
        variants: [passage('s3', 'Vouchers improved diets in the north.', 'Vouchers improved diets')],
      },
      passage('s2', 'Transfers reached most households.', 'reached most households'),
    ],
  },
];
const EXCERPTS_OFF = { excerpts: false, onExcerptsChange: vi.fn(), sections: SECTIONS };
const EXCERPTS_ON = { ...EXCERPTS_OFF, excerpts: true };

const EVIDENCE_LAB = 'Evidence Lab';

describe('BriefReferences', () => {
  test('offers both grouping checkboxes, unticked by default', () => {
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="passage" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    expect(screen.getByRole('checkbox', { name: MULTIPLE })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: SINGLE })).not.toBeChecked();
  });

  test('renders nothing when there are no references', () => {
    const view = render(
      <BriefReferences {...EXCERPTS_OFF} references={[]} groups={[]} grouping="passage" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    expect(view.container).toBeEmptyDOMElement();
  });

  test('ticking a checkbox selects that grouping; unticking returns to per passage', () => {
    const onChange = vi.fn();
    const view = render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="passage" onGroupingChange={onChange} onSourceClick={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole('checkbox', { name: SINGLE }));
    expect(onChange).toHaveBeenLastCalledWith('document-single');

    view.rerender(
      <BriefReferences {...EXCERPTS_OFF} references={PER_DOCUMENT} groups={[]} grouping="document-single" onGroupingChange={onChange} onSourceClick={vi.fn()} />,
    );
    expect(screen.getByRole('checkbox', { name: SINGLE })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: MULTIPLE })).not.toBeChecked();
    fireEvent.click(screen.getByRole('checkbox', { name: SINGLE }));
    expect(onChange).toHaveBeenLastCalledWith('passage');
  });

  test('the two groupings are exclusive: ticking one replaces the other', () => {
    const onChange = vi.fn();
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_DOCUMENT} groups={[]} grouping="document-single" onGroupingChange={onChange} onSourceClick={vi.fn()} />,
    );
    fireEvent.click(screen.getByRole('checkbox', { name: MULTIPLE }));
    expect(onChange).toHaveBeenLastCalledWith('document-multiple');
  });

  test('per passage: one row per citation with its page', () => {
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="passage" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const rows = document.querySelectorAll('.brief-footnote-row');
    expect(Array.from(rows).map((r) => r.textContent)).toEqual([
      '1Doc One, p.32',
      '2Doc Two, p.4',
      '3Doc One, p.56',
    ]);
  });

  test('multiple per document: one row per document with each number and page', () => {
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="document-multiple" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const rows = document.querySelectorAll('.brief-footnote-group');
    expect(Array.from(rows).map((r) => r.textContent)).toEqual([
      'Doc One1 p. 323 p. 56',
      'Doc Two2 p. 4',
    ]);
  });

  test('single per document: one row per document, numbered, with no page numbers', () => {
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_DOCUMENT} groups={[]} grouping="document-single" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const rows = document.querySelectorAll('.brief-footnote-row');
    expect(Array.from(rows).map((r) => r.textContent)).toEqual(['1Doc One', '2Doc Two']);
    expect(document.body.textContent).not.toMatch(/p\.\s*\d/);
  });

  test('clicking a document-level reference opens its first cited passage', () => {
    const onSourceClick = vi.fn();
    render(
      <BriefReferences {...EXCERPTS_OFF} references={PER_DOCUMENT} groups={[]} grouping="document-single" onGroupingChange={vi.fn()} onSourceClick={onSourceClick} />,
    );
    fireEvent.click(screen.getByText(DOC_ONE));
    expect(onSourceClick).toHaveBeenCalledWith(expect.objectContaining({ docId: 'd1', page: 32 }));
  });

  test('offers the excerpt checkbox, unticked when excerpts are off, and reports a tick', () => {
    const onExcerptsChange = vi.fn();
    render(
      <BriefReferences {...EXCERPTS_OFF} onExcerptsChange={onExcerptsChange} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="passage" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const box = screen.getByRole('checkbox', { name: REFERENCE_EXCERPTS_LABEL });
    expect(box).not.toBeChecked();
    expect(screen.queryByText(/Cash was cheaper/)).not.toBeInTheDocument();
    fireEvent.click(box);
    expect(onExcerptsChange).toHaveBeenCalledWith(true);
  });

  test('with excerpts on, shows each reference its excerpt with the hover highlights and section path', () => {
    const { container } = render(
      <BriefReferences {...EXCERPTS_ON} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="passage" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    expect(screen.getByRole('checkbox', { name: REFERENCE_EXCERPTS_LABEL })).toBeChecked();
    const blocks = container.querySelectorAll('.brief-footnote-excerpt');
    expect([...blocks].map((b) => b.textContent)).toEqual([
      'Findings > CostsCash was cheaper than food in the south.',
      'Transfers reached most households.',
      'Vouchers improved diets in the north.',
    ]);
    expect([...container.querySelectorAll('.brief-footnote-excerpt mark')].map((m) => m.textContent)).toEqual([
      'Cash was cheaper',
      'reached most households',
      'Vouchers improved diets',
    ]);
  });

  test('with excerpts on and one number per document, shows every cited passage labelled with its page', () => {
    const { container } = render(
      <BriefReferences {...EXCERPTS_ON} references={PER_DOCUMENT} groups={[]} grouping="document-single" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const metas = [...container.querySelectorAll('.brief-footnote-excerpt-meta')].map((m) => m.textContent);
    expect(metas).toEqual(['p. 32 · Findings > Costs', 'p. 56', 'p. 4']);
  });

  test('with excerpts on and grouped by document, labels each excerpt with its number and page', () => {
    const { container } = render(
      <BriefReferences {...EXCERPTS_ON} references={PER_PASSAGE} groups={PER_PASSAGE_GROUPS} grouping="document-multiple" onGroupingChange={vi.fn()} onSourceClick={vi.fn()} />,
    );
    const metas = [...container.querySelectorAll('.brief-footnote-excerpt-meta')].map((m) => m.textContent);
    expect(metas).toEqual(['1 p. 32 · Findings > Costs', '3 p. 56', '2 p. 4']);
  });

  test('offers where the Word links point: the source document by default, or Evidence Lab', () => {
    const onChange = vi.fn();
    const view = render(
      <BriefReferences
        {...EXCERPTS_OFF}
        references={PER_PASSAGE}
        grouping="passage"
        onGroupingChange={vi.fn()}
        onSourceClick={vi.fn()}
        wordLinkTarget="source"
        onWordLinkTargetChange={onChange}
      />,
    );
    const group = screen.getByRole('radiogroup', { name: 'Word export links point to' });
    expect(group).toHaveTextContent('Word links to');
    expect(screen.getByRole('radio', { name: 'Source document' })).toBeChecked();
    expect(screen.getByRole('radio', { name: EVIDENCE_LAB })).not.toBeChecked();

    fireEvent.click(screen.getByRole('radio', { name: EVIDENCE_LAB }));
    expect(onChange).toHaveBeenCalledWith('evidence_lab');

    view.rerender(
      <BriefReferences
        {...EXCERPTS_OFF}
        references={PER_PASSAGE}
        grouping="passage"
        onGroupingChange={vi.fn()}
        onSourceClick={vi.fn()}
        wordLinkTarget="evidence_lab"
        onWordLinkTargetChange={onChange}
      />,
    );
    expect(screen.getByRole('radio', { name: EVIDENCE_LAB })).toBeChecked();
  });
});
