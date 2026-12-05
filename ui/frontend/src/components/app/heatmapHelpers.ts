import API_BASE_URL from '../../config';
import type { SearchResult } from '../../types/api';

/** A PDF address the result carries itself, or '' when it has none. */
export const explicitResultUrl = (result: SearchResult): string =>
  result.pdf_url
  || result.metadata?.pdf_url
  || result.metadata?.document_url
  || result.metadata?.url
  || '';

/**
 * The folder holding the result's parsed document: from the result, its
 * metadata or metadata.sys_data, or else built from its data source,
 * organisation, year and document id. '' when none of these is known.
 */
export const resultParsedFolder = (result: SearchResult): string => {
  const parsedFolder = result.sys_parsed_folder
    || result.metadata?.sys_parsed_folder
    || result.metadata?.sys_data?.sys_parsed_folder;
  if (parsedFolder) return parsedFolder;
  if (result.organization && result.year && result.doc_id) {
    const dataSource = result.data_source || result.metadata?.data_source || '';
    return `data/${dataSource}/parsed/${result.organization}/${result.year}/${result.doc_id}`;
  }
  return '';
};

/**
 * Where the result's document can be opened: its own PDF address, or the
 * API's file address for its parsed folder (with the page, in chunk mode).
 * '' when neither is known.
 */
export const resolveResultUrl = (result: SearchResult): string => {
  const explicit = explicitResultUrl(result);
  if (explicit) return explicit;
  const parsedFolder = resultParsedFolder(result);
  if (!parsedFolder) return '';
  const url = `${API_BASE_URL}/file/${parsedFolder}/document.pdf`;
  return result.page_num ? `${url}#page=${result.page_num}` : url;
};

/**
 * The row part of the cell pop-up's heading: "Query 2" for query rows, or
 * "<row dimension's label>: <row value's name>" for the others.
 */
export const cellModalRowHeading = (
  rowDimension: string,
  rowIndex: number,
  rowOptions: Array<{ value: string; label: string }>,
  rowName: string,
): string => {
  if (rowDimension === 'queries') return `Query ${rowIndex + 1}`;
  const label = rowOptions.find((option) => option.value === rowDimension)?.label || rowDimension;
  return `${label}: ${rowName}`;
};
