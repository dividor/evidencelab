import {
  passageExcerpts,
  passageMatches,
  referenceExcerptsOf,
  sourceCopiesById,
} from '../components/brief/referenceExcerpts';
import { assembleBriefForExport, briefWordExportOptions } from '../components/brief/BriefTab';
import { BriefReference } from '../components/brief/briefTypes';
import { SourceReference } from '../types/api';
import { highlightSegments } from '../utils/textHighlighting';

const CHEAPER = 'Cash was cheaper';
const DIETS = 'Vouchers improved diets';
const FOOD_LATE = 'Food arrived late.';
const BOTH_FINDINGS = 'Cash was cheaper than food. Vouchers improved diets.';

const source = (sourceId: string, text: string, over: Partial<SourceReference> = {}): SourceReference => ({
  chunkId: sourceId,
  docId: 'd1',
  title: 'Doc One',
  text,
  score: 0,
  sourceId,
  ...over,
});
const claim = (matchedText: string) => ({ claim: matchedText, matches: [{ start: 0, end: 5, matchedText }] });

// Section a cites s1 with s3 riding along under the same number; section b
// cites s1 again from another sentence.
const SECTIONS = [
  {
    sources: [
      source('s1', '-- Findings > Costs --\nCash was cheaper than food. Vouchers improved diets.', {
        claimMatches: [claim(CHEAPER)],
        variants: [source('s3', FOOD_LATE, { semanticMatches: [{ start: 0, end: 4, matchedText: 'Food' }] })],
      }),
    ],
  },
  { sources: [source('s1', BOTH_FINDINGS, { claimMatches: [claim(DIETS), claim(CHEAPER)] })] },
];

describe('sourceCopiesById', () => {
  test('collects every copy of a source across sections, variants included', () => {
    const copies = sourceCopiesById(SECTIONS);
    expect(copies.get('s1')).toHaveLength(2);
    expect(copies.get('s3')?.[0].text).toBe(FOOD_LATE);
    expect(copies.has('s2')).toBe(false);
  });
});

describe('passageMatches', () => {
  test('joins the highlights of every sentence citing the passage, each once', () => {
    const matches = passageMatches(sourceCopiesById(SECTIONS).get('s1')!);
    expect(matches.map((m) => m.matchedText)).toEqual([CHEAPER, DIETS]);
  });

  test('uses the search highlights when no sentence has its own', () => {
    expect(passageMatches(sourceCopiesById(SECTIONS).get('s3')!).map((m) => m.matchedText)).toEqual(['Food']);
  });

  test('is empty when the passage has no highlights at all', () => {
    expect(passageMatches([source('s9', 'Plain text.')])).toEqual([]);
  });
});

describe('passageExcerpts', () => {
  test('splits off the heading path and keeps the API order and pages', () => {
    const excerpts = passageExcerpts(
      [{ sourceId: 's1', page: 32 }, { sourceId: 's3', page: 56 }],
      sourceCopiesById(SECTIONS),
    );
    expect(excerpts).toEqual([
      expect.objectContaining({ sourceId: 's1', page: 32, section: 'Findings > Costs', text: BOTH_FINDINGS }),
      expect.objectContaining({ sourceId: 's3', page: 56, section: null, text: FOOD_LATE }),
    ]);
  });

  test('leaves out a passage that is not in the sections yet', () => {
    expect(passageExcerpts([{ sourceId: 'gone', page: 1 }], sourceCopiesById(SECTIONS))).toEqual([]);
  });
});

describe('the Word export of a brief with excerpts', () => {
  const reference: BriefReference = {
    n: 1,
    sourceId: 's1',
    docId: 'd1',
    title: 'Doc One',
    page: null,
    passages: [{ sourceId: 's1', page: 32 }, { sourceId: 's3', page: 56 }],
  };
  const brief = (referenceExcerpts: boolean) => ({
    sections: SECTIONS as never,
    numbers: ['1'],
    numberHeadings: false,
    references: [reference],
    referenceExcerpts,
  });

  test('with the box ticked, hands each reference its excerpts', () => {
    const { excerpts } = assembleBriefForExport(brief(true), 'wfp');
    expect(excerpts).toEqual(referenceExcerptsOf([reference], SECTIONS));
    expect(excerpts?.[0].map((e) => e.sourceId)).toEqual(['s1', 's3']);
    const opts = briefWordExportOptions(
      { briefTitle: 'T', referenceGrouping: 'document-single', wordLinkTarget: 'source', sourceFilterInfo: { labels: [] } as never },
      '',
      [],
      'wfp',
      excerpts,
    );
    expect(opts.referenceExcerpts).toBe(excerpts);
  });

  test('with the box unticked, hands over no excerpts', () => {
    expect(assembleBriefForExport(brief(false), 'wfp').excerpts).toBeUndefined();
  });
});

describe('highlightSegments', () => {
  test('cuts the text into plain and highlighted pieces, found by their text', () => {
    expect(highlightSegments('Cash was cheaper than food.', [{ matchedText: CHEAPER }])).toEqual([
      { text: CHEAPER, highlighted: true },
      { text: ' than food.', highlighted: false },
    ]);
  });

  test('highlights nothing when no phrase is found', () => {
    expect(highlightSegments(FOOD_LATE, [{ matchedText: CHEAPER }])).toEqual([
      { text: FOOD_LATE, highlighted: false },
    ]);
  });

  test('highlights nothing when the matches cover almost all the text', () => {
    const text = 'Cash was cheaper';
    expect(highlightSegments(text, [{ matchedText: text }])).toEqual([{ text, highlighted: false }]);
  });
});
