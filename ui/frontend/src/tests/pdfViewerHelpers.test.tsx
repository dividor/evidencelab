import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';

import {
  getDocumentLinks,
  SearchButtonLabel,
  SearchResultsNav,
  withDefaults,
} from '../components/PDFViewer';

const REPORT_PAGE = 'https://example.org/report';
const REPORT_PDF = 'https://example.org/report.pdf';

describe('withDefaults', () => {
  const defaults = { weight: 0.8, rerank: true, model: null as string | null, types: [] as string[] };

  test('fills in every setting the caller left out', () => {
    expect(withDefaults({}, defaults)).toEqual(defaults);
  });

  test('keeps the values the caller gave, false and 0 included', () => {
    expect(withDefaults({ weight: 0, rerank: false, types: ['x'] }, defaults)).toEqual({
      weight: 0,
      rerank: false,
      model: null,
      types: ['x'],
    });
  });

  test('an explicit undefined gets the default, as a default parameter value would', () => {
    expect(withDefaults({ weight: undefined }, defaults).weight).toBe(0.8);
  });

  test('null is kept, as a default parameter value would keep it', () => {
    expect(withDefaults({ model: null }, { ...defaults, model: 'm' }).model).toBeNull();
  });

  test('does not change the defaults it was given', () => {
    withDefaults({ weight: 1 }, defaults);

    expect(defaults.weight).toBe(0.8);
  });
});

describe('getDocumentLinks', () => {
  test('reads the report page and PDF from the top level first', () => {
    expect(
      getDocumentLinks({ report_url: REPORT_PAGE, pdf_url: REPORT_PDF, map_report_url: 'x', map_pdf_url: 'y' }),
    ).toEqual({ webUrl: REPORT_PAGE, pdfUrl: REPORT_PDF });
  });

  test('then from the mapped fields', () => {
    expect(getDocumentLinks({ map_report_url: REPORT_PAGE, map_pdf_url: REPORT_PDF })).toEqual({
      webUrl: REPORT_PAGE,
      pdfUrl: REPORT_PDF,
    });
  });

  test('does not read the raw source record, which search results no longer carry', () => {
    expect(
      getDocumentLinks({ src_doc_raw_metadata: { report_url: REPORT_PAGE, pdf_url: REPORT_PDF } }),
    ).toEqual({ webUrl: undefined, pdfUrl: undefined });
  });

  test('has neither when the metadata has none', () => {
    expect(getDocumentLinks({})).toEqual({ webUrl: undefined, pdfUrl: undefined });
  });
});

describe('SearchButtonLabel', () => {
  test('says Search when no search is running', () => {
    const { container } = render(<button><SearchButtonLabel isSearching={false} /></button>);

    expect(container.textContent).toBe('Search');
    expect(container.querySelector('.wave-char')).toBeNull();
  });

  test('spells Searching... one letter at a time, each a little later', () => {
    const { container } = render(<button><SearchButtonLabel isSearching /></button>);
    const letters = container.querySelectorAll<HTMLSpanElement>('.wave-char');

    expect(container.textContent).toBe('Searching...');
    expect(letters).toHaveLength('Searching...'.length);
    expect(letters[2].style.animationDelay).toBe('0.2s');
  });
});

describe('SearchResultsNav', () => {
  test('shows nothing before a search finds matches', () => {
    const { container } = render(
      <SearchResultsNav currentMatchIndex={0} matchCount={0} onPrev={vi.fn()} onNext={vi.fn()} />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  test('shows which match is current and moves between them', () => {
    const onPrev = vi.fn();
    const onNext = vi.fn();
    render(<SearchResultsNav currentMatchIndex={1} matchCount={5} onPrev={onPrev} onNext={onNext} />);

    expect(screen.getByText('2 of 5')).toBeInTheDocument();
    fireEvent.click(screen.getByText('↑'));
    fireEvent.click(screen.getByText('↓'));
    expect(onPrev).toHaveBeenCalledTimes(1);
    expect(onNext).toHaveBeenCalledTimes(1);
  });
});
