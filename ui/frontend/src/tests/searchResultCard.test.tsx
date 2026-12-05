import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';

import SearchResultCard from '../components/SearchResultCard';
import { SearchResult } from '../types/api';

const buildResult = (overrides: Partial<SearchResult> = {}): SearchResult => ({
  chunk_id: 'chunk-1',
  doc_id: 'doc-1',
  text: 'Sample text',
  page_num: 2,
  headings: [],
  score: 0.9,
  title: 'Report Title',
  metadata: {},
  ...overrides,
});

describe('SearchResultCard', () => {
  test('renders inline references as superscripts', () => {
    const text = 'This is a finding [12] with reference.';
    const result = buildResult({
      chunk_elements: [
        {
          element_type: 'text',
          text,
          label: 'text',
          inline_references: [
            {
              number: 12,
              position: text.indexOf('12'),
              pattern: 'square_bracket',
            },
          ],
          page: 2,
          position_hint: 0.1,
        },
      ],
    });

    render(
      <SearchResultCard
        result={result}
        query="finding"
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={vi.fn()}
      />
    );

    const superscripts = document.querySelectorAll('sup.inline-reference-number');
    expect(superscripts).toHaveLength(1);
    expect(superscripts[0].textContent).toBe('12');
  });

  test('renders caption elements with caption styling', () => {
    const result = buildResult({
      chunk_elements: [
        {
          element_type: 'text',
          text: 'FIGURE 1. Example Caption',
          label: 'caption',
          page: 1,
          position_hint: 0.2,
        },
      ],
    });

    render(
      <SearchResultCard
        result={result}
        query="figure"
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={vi.fn()}
      />
    );

    const captions = document.querySelectorAll('.result-snippet-caption');
    expect(captions).toHaveLength(1);
    expect(captions[0].textContent).toContain('FIGURE 1');
  });

  test('metadata button triggers metadata modal', () => {
    const onOpenMetadata = vi.fn();
    const result = buildResult({
      metadata: {
        toc_classified: '[H2] Contents | page 1',
      },
    });

    render(
      <SearchResultCard
        result={result}
        query=""
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={onOpenMetadata}
        onLanguageChange={vi.fn()}
      />
    );

    const metadataButton = screen.getByRole('button', { name: 'Metadata' });
    fireEvent.click(metadataButton);
    expect(onOpenMetadata).toHaveBeenCalledWith(result);
  });

  test('the language picker has a name screen readers announce', () => {
    const onLanguageChange = vi.fn();
    const result = buildResult();

    render(
      <SearchResultCard
        result={result}
        query=""
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={onLanguageChange}
      />
    );

    fireEvent.change(screen.getByRole('combobox', { name: 'Language' }), { target: { value: 'fr' } });
    expect(onLanguageChange).toHaveBeenCalledWith(result, 'fr');
  });

  test('a failed translation is shown as an error, with the original text kept', () => {
    const result = buildResult({
      text: 'Original English text',
      translation_error: 'Translation failed. Please try again.',
    });

    render(
      <SearchResultCard
        result={result}
        query=""
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={vi.fn()}
      />
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Translation failed. Please try again.');
    expect(screen.getByRole('combobox', { name: 'Language' })).toHaveValue('en');
  });

  test('no error is shown when translation has not failed', () => {
    render(
      <SearchResultCard
        result={buildResult()}
        query=""
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={vi.fn()}
      />
    );

    expect(screen.queryByRole('alert')).toBeNull();
  });
});
