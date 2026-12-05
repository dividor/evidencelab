/**
 * Unit tests for the Word export utility.
 *
 * Strategy:
 *   - Pure helpers (filename, link resolution, markdown→paragraphs) are tested
 *     directly for determinism.
 *   - The end-to-end Blob path is exercised by generating a real docx, unzipping
 *     it via jszip (a transitive dep of the `docx` package), and asserting that
 *     word/document.xml contains the query, AI summary content, every result's
 *     title, the FULL excerpt, and working hyperlinks.
 */
import JSZip from 'jszip';
import { Paragraph } from 'docx';

import {
  DOCX_MIME,
  buildExportFilename,
  exportResultsToDocxBlob,
  fetchResultImages,
  markdownToParagraphs,
  resolveResultLink,
  type DocLinks,
  type ExportOptions,
} from '../exportResultsToDocx';
import { buildGroupedReferences, extractCitedNumbers } from '../citations';
import type { SearchResult } from '../../types/api';
import { wordLinks } from '../../tests/helpers/wordLinks';

const makeResult = (overrides: Partial<SearchResult> = {}): SearchResult => ({
  chunk_id: 'c1',
  doc_id: 'd1',
  text: 'The impact of climate related shocks and stresses on food security in Bangladesh could be severe. Smallholder farmers are disproportionately affected.',
  page_num: 12,
  headings: ['Executive Summary', 'Food Security'],
  score: 0.876,
  title: 'Sample Evaluation Report',
  organization: 'UNDP',
  year: '2023',
  metadata: {},
  ...overrides,
});

describe('buildExportFilename', () => {
  const FIXED = new Date('2026-04-22T09:05:00.000Z');
  test('slugifies query and appends YYYYMMDD-HHMM stamp', () => {
    const name = buildExportFilename('Impact of Climate Change on Food Security!', FIXED);
    expect(name).toMatch(/^evidencelab-search-impact-of-climate-change-on-food-security-\d{8}-\d{4}\.docx$/);
  });
  test('handles empty query with a sensible default', () => {
    const name = buildExportFilename('   ', FIXED);
    expect(name).toMatch(/^evidencelab-search-search-\d{8}-\d{4}\.docx$/);
  });
  test('caps the slug length', () => {
    const longQuery = 'a'.repeat(200);
    const name = buildExportFilename(longQuery, FIXED);
    const slugPart = name.split('-').slice(2, -2).join('-');
    expect(slugPart.length).toBeLessThanOrEqual(60);
  });
});

const LINKS: DocLinks = { siteOrigin: 'https://evidencelab.ai', target: 'source', apiBase: '/api' };

const HTTPS_EXAMPLE_ORG_REPORTS_R1 = 'https://example.org/reports/r1.pdf';
const IMPACT_OF_CLIMATE_CHANGE_ON = 'impact of climate change on food security';
const BANGLADESH_NUTRITION_EVALUATION = 'Bangladesh Nutrition Evaluation';
const SAHEL_FOOD_SECURITY_REVIEW = 'Sahel Food Security Review';
const REFERENCES = '>References<';

describe('resolveResultLink', () => {
  test('prefers a top-level pdf_url when present and appends page anchor', () => {
    const link = resolveResultLink(
      makeResult({ pdf_url: HTTPS_EXAMPLE_ORG_REPORTS_R1, page_num: 12 }),
      LINKS,
    );
    expect(link).toBe('https://example.org/reports/r1.pdf#page=12');
  });
  test('omits page anchor on pdf_url when page_num is missing', () => {
    const link = resolveResultLink(
      makeResult({ pdf_url: HTTPS_EXAMPLE_ORG_REPORTS_R1, page_num: undefined }),
      LINKS,
    );
    expect(link).toBe(HTTPS_EXAMPLE_ORG_REPORTS_R1);
  });
  test('replaces an existing #page= fragment instead of duplicating', () => {
    const link = resolveResultLink(
      makeResult({ pdf_url: 'https://example.org/reports/r1.pdf#page=1', page_num: 5 }),
      LINKS,
    );
    expect(link).toBe('https://example.org/reports/r1.pdf#page=5');
  });
  test('falls back to metadata.pdf_url with page anchor', () => {
    const link = resolveResultLink(
      makeResult({
        pdf_url: undefined,
        metadata: { pdf_url: 'https://example.org/meta.pdf' },
        page_num: 3,
      }),
      LINKS,
    );
    expect(link).toBe('https://example.org/meta.pdf#page=3');
  });
  test('falls back to report_url with page anchor', () => {
    const link = resolveResultLink(
      makeResult({
        pdf_url: undefined,
        report_url: 'https://example.org/report.html',
        page_num: 9,
      }),
      LINKS,
    );
    expect(link).toBe('https://example.org/report.html#page=9');
  });
  test('without a source address, falls back to the copy in Evidence Lab at the page', () => {
    const link = resolveResultLink(
      makeResult({ pdf_url: undefined, report_url: undefined, doc_id: 'abc123', page_num: 7 }),
      LINKS,
      'uneg',
    );
    expect(link).toBe('https://evidencelab.ai/api/pdf/abc123?data_source=uneg#page=7');
  });
  test('handles a trailing slash in the site origin', () => {
    const link = resolveResultLink(
      makeResult({ pdf_url: undefined, report_url: undefined, doc_id: 'abc', page_num: 1 }),
      { ...LINKS, siteOrigin: 'https://evidencelab.ai/' },
      'uneg',
    );
    expect(link.startsWith('https://evidencelab.ai/api/pdf/')).toBe(true);
    expect(link).not.toMatch(/evidencelab\.ai\/\/api/);
  });
  test('the Evidence Lab target links to its copy at the page even when the source has a PDF', () => {
    const r = makeResult({ pdf_url: HTTPS_EXAMPLE_ORG_REPORTS_R1, doc_id: 'abc 1', page_num: 4 });
    expect(resolveResultLink(r, { ...LINKS, target: 'evidence_lab' }, 'wfp')).toBe(
      'https://evidencelab.ai/api/pdf/abc%201?data_source=wfp#page=4',
    );
    expect(resolveResultLink(r, LINKS, 'wfp')).toBe('https://example.org/reports/r1.pdf#page=4');
  });
  test('an absolute API base is used as it is, and no page means no page anchor', () => {
    const r = makeResult({ doc_id: 'abc', page_num: undefined });
    expect(
      resolveResultLink(r, { ...LINKS, target: 'evidence_lab', apiBase: 'https://api.example.org/v1/' }, 'wfp'),
    ).toBe('https://api.example.org/v1/pdf/abc?data_source=wfp');
  });
});

describe('extractCitedNumbers', () => {
  test('returns unique numbers in reading order', () => {
    expect(extractCitedNumbers('a [3] b [1] c [3] d [2,1]')).toEqual([3, 1, 2]);
  });
  test('handles multi-citation brackets with whitespace', () => {
    expect(extractCitedNumbers('See [1, 4, 7].')).toEqual([1, 4, 7]);
  });
  test('returns [] when no citations present', () => {
    expect(extractCitedNumbers('plain text with no marks')).toEqual([]);
  });
});

describe('buildGroupedReferences', () => {
  test('groups by document title and renumbers in reading order', () => {
    // Mirrors AiSummaryReferences: citations are renumbered in the order the
    // summary first cites them, so a summary that cites [2], then [1], then
    // [3] reads [1], [2], [3] inline and its References list follows suit.
    const results = [
      makeResult({ title: 'Doc A', organization: 'OrgA', year: '2020', page_num: 4 }),
      makeResult({ title: 'Doc B', organization: 'OrgB', year: '2021', page_num: 1 }),
      makeResult({ title: 'Doc A', organization: 'OrgA', year: '2020', page_num: 9 }),
    ];
    const groups = buildGroupedReferences('first [2], then [1] and [3]', results);
    expect(groups).toHaveLength(2);
    // Doc B is the first group encountered (citation [2] → results[1])
    expect(groups[0].title).toBe('Doc B');
    expect(groups[0].refs.map((r) => r.sequential)).toEqual([1]);
    expect(groups[0].refs[0].result.page_num).toBe(1);
    expect(groups[1].title).toBe('Doc A');
    expect(groups[1].refs.map((r) => r.sequential)).toEqual([2, 3]);
    expect(groups[1].refs.map((r) => r.result.page_num)).toEqual([4, 9]);
  });
  test('skips out-of-range citation numbers', () => {
    const results = [makeResult({ title: 'Only Doc' })];
    const groups = buildGroupedReferences('claim [1] then bogus [99]', results);
    expect(groups).toHaveLength(1);
    expect(groups[0].refs).toHaveLength(1);
  });
  test('returns [] when summary has no citations', () => {
    expect(buildGroupedReferences('no marks here', [makeResult()])).toEqual([]);
  });
});

describe('markdownToParagraphs', () => {
  test('emits one paragraph per heading / bullet / paragraph block', () => {
    // 1 H2 + 1 H3 + 1 paragraph + 2 bullets = 5 Paragraph nodes
    const paragraphs = markdownToParagraphs(
      '## Alpha\n\n### Beta\n\nIntro paragraph with a sentence.\n\n- point one\n- point two',
    );
    expect(paragraphs).toHaveLength(5);
    // Every element is a Paragraph instance (rather than, e.g., undefined).
    for (const p of paragraphs) expect(p).toBeInstanceOf(Paragraph);
  });
  test('tolerates empty input', () => {
    expect(markdownToParagraphs('')).toEqual([]);
  });
  test('collapses consecutive blank lines into a single paragraph break', () => {
    const paragraphs = markdownToParagraphs('Line one\n\n\n\nLine two');
    expect(paragraphs).toHaveLength(2);
  });
  test('headingShift demotes ATX headings by the given amount', () => {
    const [shifted] = markdownToParagraphs('# Top', 1);
    const [unshifted] = markdownToParagraphs('# Top', 0);
    // The library's HeadingLevel values are opaque strings — assert via the
    // serialised paragraph shape that the heading level differs and is one
    // step lower.
    const shiftedJson = JSON.stringify((shifted as unknown as { properties: unknown }).properties);
    const unshiftedJson = JSON.stringify(
      (unshifted as unknown as { properties: unknown }).properties,
    );
    expect(shiftedJson).toContain('Heading2');
    expect(unshiftedJson).toContain('Heading1');
  });
  test('heading depth is clamped at H6 even with large shift', () => {
    const [p] = markdownToParagraphs('###### Deep', 5);
    const json = JSON.stringify((p as unknown as { properties: unknown }).properties);
    expect(json).toContain('Heading6');
  });
});

describe('exportResultsToDocxBlob', () => {
  const FIXED = new Date('2026-04-22T09:05:00.000Z');
  const baseOpts = {
    query: IMPACT_OF_CLIMATE_CHANGE_ON,
    aiSummary: '## Summary\n\nClimate change disrupts food systems. **Smallholders** bear the brunt.',
    dataSource: 'UN Humanitarian Evaluation Reports',
    now: () => FIXED,
    results: [
      makeResult({
        chunk_id: 'c1',
        doc_id: 'doc-1',
        title: BANGLADESH_NUTRITION_EVALUATION,
        organization: 'UNICEF',
        year: '2021',
        text: 'Climate change effects reduce rice productivity across rural Bangladesh. Smallholder resilience is limited.',
        pdf_url: 'https://example.org/reports/bangladesh.pdf',
        page_num: 42,
      }),
      makeResult({
        chunk_id: 'c2',
        doc_id: 'doc-2',
        title: SAHEL_FOOD_SECURITY_REVIEW,
        organization: 'WFP',
        year: '2022',
        text: 'Recurrent droughts compressed the rain-fed cropping window and triggered pastoralist displacement.',
        pdf_url: undefined,
        page_num: 9,
      }),
    ],
  };

  const unzip = async (blob: Blob): Promise<string> => {
    const zip = await JSZip.loadAsync(await blob.arrayBuffer());
    const doc = zip.file('word/document.xml');
    if (!doc) throw new Error('word/document.xml missing');
    return doc.async('string');
  };

  test('produces a non-empty Blob with Word MIME', async () => {
    const blob = await exportResultsToDocxBlob(baseOpts);
    expect(blob.type).toBe(DOCX_MIME);
    expect(blob.size).toBeGreaterThan(2_000);
  });

  test('docx contents include the query, AI summary, and every result title', async () => {
    const xml = await unzip(await exportResultsToDocxBlob(baseOpts));
    expect(xml).toContain('Evidence Lab');
    expect(xml).toContain(IMPACT_OF_CLIMATE_CHANGE_ON);
    // AI summary heading + body snippet
    expect(xml).toContain('Summary');
    expect(xml).toContain('Smallholders'); // bold run
    expect(xml).toContain('Climate change disrupts food systems.');
    // Result titles
    expect(xml).toContain(BANGLADESH_NUTRITION_EVALUATION);
    expect(xml).toContain(SAHEL_FOOD_SECURITY_REVIEW);
    // Metadata lines
    expect(xml).toContain('UNICEF');
    expect(xml).toContain('p. 42');
  });

  test('full excerpts are preserved (no truncation)', async () => {
    const longExcerpt =
      'Paragraph one sentence one. Paragraph one sentence two — with an em-dash and footnote [^7].' +
      '\n\n' +
      'Paragraph two covering a totally distinct topic to confirm block separation survives the round trip.';
    const opts = {
      ...baseOpts,
      results: [makeResult({ text: longExcerpt, title: 'Long Excerpt Report' })],
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    expect(xml).toContain('Paragraph one sentence one.');
    expect(xml).toContain('em-dash and footnote [^7]');
    expect(xml).toContain('Paragraph two covering a totally distinct topic');
  });

  test('hyperlinks to pdf_url are embedded in the document relationships', async () => {
    const zip = await JSZip.loadAsync(await (await exportResultsToDocxBlob(baseOpts)).arrayBuffer());
    const rels = zip.file('word/_rels/document.xml.rels');
    expect(rels).not.toBeNull();
    const relsText = await rels!.async('string');
    expect(relsText).toContain('https://example.org/reports/bangladesh.pdf');
    // A result without a source address links to its copy in Evidence Lab
    expect(relsText).toContain('/api/pdf/doc-2');
  });

  test('handles zero results gracefully (cover + summary only)', async () => {
    const xml = await unzip(
      await exportResultsToDocxBlob({ ...baseOpts, results: [] }),
    );
    expect(xml).toContain('Search Results (0)');
    expect(xml).toContain(IMPACT_OF_CLIMATE_CHANGE_ON);
  });

  test('default body and heading fonts are configured to match the web app', async () => {
    const zip = await JSZip.loadAsync(await (await exportResultsToDocxBlob(baseOpts)).arrayBuffer());
    const styles = zip.file('word/styles.xml');
    expect(styles).not.toBeNull();
    const text = await styles!.async('string');
    expect(text).toContain('Open Sans');
    expect(text).toContain('Poppins');
  });

  test('PDF hyperlinks include a #page= anchor pointing at the cited page', async () => {
    const zip = await JSZip.loadAsync(await (await exportResultsToDocxBlob(baseOpts)).arrayBuffer());
    expect(await wordLinks(zip)).toContain('https://example.org/reports/bangladesh.pdf#page=42');
  });

  test('renders a References section listing each cited document', async () => {
    const opts = {
      ...baseOpts,
      aiSummary:
        '## Findings\n\nClimate change disrupts food systems [1]. Sahel droughts compound this [2].',
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    expect(xml).toContain('References');
    expect(xml).toContain(BANGLADESH_NUTRITION_EVALUATION);
    expect(xml).toContain(SAHEL_FOOD_SECURITY_REVIEW);
    expect(xml).toContain('p.42');
    expect(xml).toContain('p.9');
  });

  test('References entries are NOT rendered as bulleted list items', async () => {
    const opts = {
      ...baseOpts,
      aiSummary: '## Findings\n\nA claim [1]. Another claim [2].',
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    // The bulleted-list paragraph property used elsewhere in this exporter
    // must not appear in the References section. (Bullet list paragraphs
    // get a `<w:numPr>` property; a clean references list should not.)
    // We assert the heading is present but no bullet-style numPr follows it
    // before the next H1 (Search Results).
    const refsIdx = xml.indexOf(REFERENCES);
    const nextH1Idx = xml.indexOf('Search Results', refsIdx);
    const refsBlock = xml.slice(refsIdx, nextH1Idx);
    expect(refsBlock).not.toContain('<w:numPr>');
  });

  test('inline [N] citations in the body become hyperlinks to the cited result', async () => {
    const opts = {
      ...baseOpts,
      aiSummary:
        '## Findings\n\nClimate change disrupts food systems [1]. Sahel droughts compound this [2].',
    };
    const zip = await JSZip.loadAsync(
      await (await exportResultsToDocxBlob(opts)).arrayBuffer(),
    );
    const links = (await wordLinks(zip)).join('\n');
    // Both result-1 PDF and result-2 fallback SPA link should be referenced
    // via hyperlink relationships, sourced from the inline [N] markers.
    expect(links).toContain('https://example.org/reports/bangladesh.pdf#page=42');
    expect(links).toContain('/api/pdf/doc-2');
  });

  test('References section uses each document\'s own citation numbers', async () => {
    // Two distinct citations for the same first document — the references
    // entry should list both numbers (1 and 3 in citation order), not 1 and 2.
    const opts = {
      ...baseOpts,
      aiSummary: 'Claim A [1]. Claim B [2]. Follow-up on A [3].',
      results: [
        makeResult({
          chunk_id: 'c1',
          doc_id: 'doc-1',
          title: 'Same Doc',
          pdf_url: 'https://example.org/same.pdf',
          page_num: 5,
        }),
        makeResult({
          chunk_id: 'c2',
          doc_id: 'doc-2',
          title: 'Other Doc',
          page_num: 3,
        }),
        makeResult({
          chunk_id: 'c3',
          doc_id: 'doc-1',
          title: 'Same Doc',
          pdf_url: 'https://example.org/same.pdf',
          page_num: 11,
        }),
      ],
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    const refsIdx = xml.indexOf(REFERENCES);
    expect(refsIdx).toBeGreaterThan(-1);
    const refsBlock = xml.slice(refsIdx);
    // The first reference entry (Same Doc) should contain BOTH 1 and 3
    // — visible as separate hyperlink runs inside a single bracketed
    // group at the start of the entry.
    expect(refsBlock).toMatch(/Same Doc/);
    expect(refsBlock).toMatch(/>1</);
    expect(refsBlock).toMatch(/>3</);
    expect(refsBlock).toMatch(/p\.5/);
    expect(refsBlock).toMatch(/p\.11/);
  });

  test('inline [N] markers are renumbered sequentially, matching the screen and References', async () => {
    // Regression for the citation discrepancy: when a summary cites
    // non-contiguous result indices (#3 and #7), the on-screen summary
    // renumbers them to [1] and [2]. The docx export must do the same for its
    // inline body markers — previously it rendered the original 3 and 7,
    // disagreeing with both the screen and its own References section.
    const results = Array.from({ length: 7 }, (_, i) =>
      makeResult({
        chunk_id: `c${i + 1}`,
        doc_id: `doc-${i + 1}`,
        title: `Doc ${i + 1}`,
        pdf_url: `https://example.org/doc-${i + 1}.pdf`,
        page_num: i + 1,
      }),
    );
    const opts = {
      ...baseOpts,
      aiSummary: '## Findings\n\nFirst point [3]. Second point [7].',
      results,
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    // Isolate the AI summary body (between its heading and the References
    // heading) so we inspect only the inline markers, not page numbers or
    // result-card numbering elsewhere in the document.
    const body = xml.slice(xml.indexOf('Findings'), xml.indexOf(REFERENCES));
    // Inline markers render the sequential display numbers...
    expect(body).toMatch(/<w:t[^>]*>1<\/w:t>/);
    expect(body).toMatch(/<w:t[^>]*>2<\/w:t>/);
    // ...never the original cited indices.
    expect(body).not.toMatch(/<w:t[^>]*>3<\/w:t>/);
    expect(body).not.toMatch(/<w:t[^>]*>7<\/w:t>/);
  });

  test('omits References section when the summary has no citations', async () => {
    const opts = {
      ...baseOpts,
      aiSummary: '## Notes\n\nNo bracketed citations in this body.',
    };
    const xml = await unzip(await exportResultsToDocxBlob(opts));
    // Heading text 'References' must not appear in document.xml when the
    // summary cites nothing — keeps short summaries clean.
    expect(xml).not.toContain(REFERENCES);
  });

  test('H1 default style is bigger than H2 and brand blue', async () => {
    const zip = await JSZip.loadAsync(
      await (await exportResultsToDocxBlob(baseOpts)).arrayBuffer(),
    );
    const styles = await zip.file('word/styles.xml')!.async('string');
    // The `default` heading styles are written into styles.xml. We assert
    // the H1 size is strictly greater than H2 and that H1 carries the
    // brand-primary blue (5B8FA8). Sizes are in half-points so we look
    // for `<w:sz w:val="40"` (H1) vs `<w:sz w:val="28"` (H2).
    expect(styles).toMatch(/Heading1[\s\S]*?w:val="40"/);
    expect(styles).toMatch(/Heading1[\s\S]*?w:val="5B8FA8"/);
    expect(styles).toMatch(/Heading2[\s\S]*?w:val="28"/);
  });
});

describe('table & figure screenshots', () => {
  // Fixed clock for deterministic timestamps; the exact value is irrelevant
  // (no assertion depends on it) so we use an epoch number rather than repeat
  // the date-string literal used elsewhere in this file.
  const FIXED = new Date(1_745_312_700_000);

  // 1×1 transparent PNG — valid enough to embed and to exercise byte-based
  // dimension decoding (its IHDR header encodes a 1×1 image).
  const PNG_1x1_BASE64 =
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

  const pngArrayBuffer = (): ArrayBuffer => {
    const buf = Buffer.from(PNG_1x1_BASE64, 'base64');
    return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  };

  /** A mock `fetch` that returns the 1×1 PNG (or fails) for the /file/ URL. */
  const mockImageFetch = (mode: 'ok' | 'notfound' | 'reject' = 'ok') =>
    vi.fn(async () => {
      if (mode === 'reject') throw new Error('network down');
      return {
        ok: mode === 'ok',
        arrayBuffer: async () => pngArrayBuffer(),
      } as unknown as Response;
    }) as unknown as typeof fetch;

  /** A result whose chunk contains a table screenshot plus the (redundant)
   *  flattened cell text — mirrors what the on-screen card receives. */
  const tableResult = (overrides: Partial<SearchResult> = {}): SearchResult =>
    makeResult({
      chunk_id: 'tbl',
      doc_id: 'doc-tbl',
      title: 'Strategic Evaluation with a Table',
      page_num: 99,
      text: 'Minimum 6 9 Maximum 26 9 Average 15 9',
      chunk_elements: [
        {
          element_type: 'table',
          image_path: '/data/uneg/tables/table_18.png',
          image_size: [600, 300],
          num_rows: 3,
          num_cols: 3,
          rows: [
            [{ text: 'Minimum' }, { text: '6' }, { text: '9' }],
            [{ text: 'Maximum' }, { text: '26' }, { text: '9' }],
            [{ text: 'Average' }, { text: '15' }, { text: '9' }],
          ],
          page: 99,
          position_hint: 1,
        },
      ],
      ...overrides,
    });

  const exportOpts = (over: Partial<ExportOptions> = {}): ExportOptions => ({
    query: 'tables',
    results: [tableResult()],
    now: () => FIXED,
    fileBaseUrl: '/api',
    fetchFn: mockImageFetch(),
    ...over,
  });

  const mediaFiles = (zip: JSZip): string[] =>
    Object.keys(zip.files).filter((n) => n.startsWith('word/media/'));

  const unzipDoc = async (blob: Blob): Promise<string> => {
    const zip = await JSZip.loadAsync(await blob.arrayBuffer());
    return zip.file('word/document.xml')!.async('string');
  };

  test('embeds the table screenshot as an image in the docx', async () => {
    const zip = await JSZip.loadAsync(
      await (await exportResultsToDocxBlob(exportOpts())).arrayBuffer(),
    );
    expect(mediaFiles(zip).length).toBeGreaterThan(0);
  });

  test('fetches the screenshot from the same /file/ URL the card uses', async () => {
    const fetchFn = mockImageFetch();
    await exportResultsToDocxBlob(exportOpts({ fetchFn }));
    expect(fetchFn).toHaveBeenCalledWith('/api/file/data/uneg/tables/table_18.png');
  });

  test('drops the redundant flattened table text when the screenshot is embedded', async () => {
    const xml = await unzipDoc(await exportResultsToDocxBlob(exportOpts()));
    expect(xml).toContain('Strategic Evaluation with a Table'); // title kept
    expect(xml).not.toContain('Maximum 26'); // mangled table text suppressed
  });

  test('skips a screenshot that fails to fetch but still produces the document', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const blob = await exportResultsToDocxBlob(
      exportOpts({ fetchFn: mockImageFetch('reject') }),
    );
    expect(blob.type).toBe(DOCX_MIME);
    const zip = await JSZip.loadAsync(await blob.arrayBuffer());
    expect(mediaFiles(zip).length).toBe(0);
    // With no image embedded, the text is no longer redundant and falls back in,
    // so the reader still gets the table content (as text) rather than nothing.
    expect(await unzipDoc(blob)).toContain('Maximum 26');
    warn.mockRestore();
  });

  test('skips a 404 screenshot without throwing', async () => {
    const blob = await exportResultsToDocxBlob(
      exportOpts({ fetchFn: mockImageFetch('notfound') }),
    );
    const zip = await JSZip.loadAsync(await blob.arrayBuffer());
    expect(mediaFiles(zip).length).toBe(0);
  });

  test('fetchResultImages returns empty when no fileBaseUrl is set', async () => {
    const map = await fetchResultImages({ query: 'x', results: [tableResult()] });
    expect(map.size).toBe(0);
  });

  test('fetchResultImages decodes the type and scales the size to fit the page', async () => {
    const map = await fetchResultImages(exportOpts());
    const img = map.get('data/uneg/tables/table_18.png');
    expect(img).toBeDefined();
    expect(img!.type).toBe('png');
    // image_size [600, 300] is exactly the max width, so it is kept at 2:1.
    expect(img!.width).toBe(600);
    expect(img!.height).toBe(300);
  });

  test('embeds a referenced figure screenshot too (sized from decoded bytes)', async () => {
    const result = makeResult({
      chunk_id: 'fig',
      doc_id: 'doc-fig',
      title: 'Report With A Figure',
      page_num: 5,
      text: 'See Figure 2 for details.',
      chunk_elements: [
        {
          element_type: 'text',
          text: 'See Figure 2 for details.',
          label: 'text',
          page: 5,
          position_hint: 0,
        },
        {
          element_type: 'image',
          path: '/data/uneg/figs/figure-2.png',
          bbox: [0, 0, 300, 200],
          page: 5,
          position_hint: 1,
        },
      ],
    });
    const fetchFn = mockImageFetch();
    const blob = await exportResultsToDocxBlob({
      query: 'figs',
      results: [result],
      now: () => FIXED,
      fileBaseUrl: '/api',
      fetchFn,
    });
    expect(fetchFn).toHaveBeenCalledWith('/api/file/data/uneg/figs/figure-2.png');
    const zip = await JSZip.loadAsync(await blob.arrayBuffer());
    expect(mediaFiles(zip).length).toBeGreaterThan(0);
  });
});
