import {
  cellModalRowHeading,
  explicitResultUrl,
  resolveResultUrl,
  resultParsedFolder,
} from '../components/app/heatmapHelpers';
import type { SearchResult } from '../types/api';

vi.mock('../config', () => ({ __esModule: true, default: '/api' }));

const PDF = 'https://example.org/report.pdf';
const FOLDER = 'data/uneg/parsed/UNDP/2024/d1';

const result = (fields: Record<string, unknown>): SearchResult => fields as unknown as SearchResult;

describe('heatmap helpers: explicitResultUrl', () => {
  test.each([
    [{ pdf_url: PDF, metadata: { pdf_url: 'other' } }, PDF],
    [{ metadata: { pdf_url: PDF, document_url: 'other' } }, PDF],
    [{ metadata: { document_url: PDF, url: 'other' } }, PDF],
    [{ metadata: { url: PDF } }, PDF],
    [{ metadata: {} }, ''],
    [{}, ''],
  ])('%j gives %j', (fields, expected) => {
    expect(explicitResultUrl(result(fields))).toBe(expected);
  });
});

describe('heatmap helpers: resultParsedFolder', () => {
  test('takes the result\'s own folder first, then its metadata', () => {
    expect(resultParsedFolder(result({ sys_parsed_folder: FOLDER, metadata: { sys_parsed_folder: 'x' } }))).toBe(FOLDER);
    expect(resultParsedFolder(result({ metadata: { sys_parsed_folder: FOLDER } }))).toBe(FOLDER);
  });

  test('does not read the archived record copy, which search results no longer carry', () => {
    expect(resultParsedFolder(result({ metadata: { sys_data: { sys_parsed_folder: FOLDER } } }))).toBe('');
  });

  test('builds the folder from the data source, organisation, year and document id', () => {
    const fields = { organization: 'UNDP', year: 2024, doc_id: 'd1' };

    expect(resultParsedFolder(result({ ...fields, data_source: 'uneg' }))).toBe(FOLDER);
    expect(resultParsedFolder(result({ ...fields, metadata: { data_source: 'uneg' } }))).toBe(FOLDER);
    expect(resultParsedFolder(result(fields))).toBe('data//parsed/UNDP/2024/d1');
  });

  test('is empty when the folder can\'t be found or built', () => {
    expect(resultParsedFolder(result({ organization: 'UNDP', year: 2024 }))).toBe('');
  });
});

describe('heatmap helpers: resolveResultUrl', () => {
  test('prefers the result\'s own PDF address', () => {
    expect(resolveResultUrl(result({ pdf_url: PDF, sys_parsed_folder: FOLDER, page_num: 3 }))).toBe(PDF);
  });

  test('otherwise uses the API\'s file address, with the page when there is one', () => {
    expect(resolveResultUrl(result({ sys_parsed_folder: FOLDER }))).toBe(`/api/file/${FOLDER}/document.pdf`);
    expect(resolveResultUrl(result({ sys_parsed_folder: FOLDER, page_num: 7 }))).toBe(
      `/api/file/${FOLDER}/document.pdf#page=7`,
    );
  });

  test('is empty when there is neither', () => {
    expect(resolveResultUrl(result({ metadata: {} }))).toBe('');
  });
});

describe('heatmap helpers: cellModalRowHeading', () => {
  const rowOptions = [
    { value: 'queries', label: 'Search query' },
    { value: 'document_type', label: 'Document type' },
  ];

  test('query rows are numbered from 1', () => {
    expect(cellModalRowHeading('queries', 1, rowOptions, 'ignored')).toBe('Query 2');
  });

  test('other rows show the dimension\'s label and the row\'s name', () => {
    expect(cellModalRowHeading('document_type', 0, rowOptions, 'Evaluation')).toBe('Document type: Evaluation');
  });

  test('a dimension without a label shows its key', () => {
    expect(cellModalRowHeading('tag_sdg', 0, rowOptions, 'No Poverty')).toBe('tag_sdg: No Poverty');
  });
});
