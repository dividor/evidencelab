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

  test('renders footnote markers in a translated passage as raised numbers', () => {
    const result = buildResult({
      text: 'A finding.[^110]',
      translated_snippet:
        'Une conclusion sur les transferts. [^110] Une autre conclusion.\n\n[^110] PAM. Novembre 2024.',
      translated_language: 'fr',
    });

    render(
      <SearchResultCard
        result={result}
        query="transferts"
        isSelected={false}
        onClick={vi.fn()}
        onOpenMetadata={vi.fn()}
        onLanguageChange={vi.fn()}
      />
    );

    const snippet = document.querySelector('.result-snippet.user-content');
    expect(snippet).not.toBeNull();
    expect(snippet?.textContent).not.toContain('[^110]');
    const raised = snippet?.querySelectorAll('sup.reference-number') ?? [];
    expect(raised).toHaveLength(2);
    expect([...raised].map((node) => node.textContent)).toEqual(['110', '110']);
    expect(screen.getByText(/Une conclusion sur les/)).toBeInTheDocument();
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
