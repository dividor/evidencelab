import React from 'react';
import { render } from '@testing-library/react';

import { SearchButtonText, searchPlaceholder } from '../components/SearchBox';

const setWidth = (width: number) => {
  Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: width });
};

const GREETING = '  Ask about school meals  ';
const GENERIC = 'Search documents';

describe('searchPlaceholder', () => {
  const originalWidth = window.innerWidth;

  afterEach(() => {
    setWidth(originalWidth);
  });

  test('names the dataset and its size on a wide screen', () => {
    setWidth(1400);

    expect(searchPlaceholder({ isLanding: false, datasetName: 'UNEG', documentCount: 12345 })).toBe(
      `Search ${(12345).toLocaleString()} UNEG`,
    );
  });

  test('says Search documents when the dataset or its size is unknown', () => {
    setWidth(1400);

    expect(searchPlaceholder({ isLanding: false, datasetName: 'UNEG' })).toBe(GENERIC);
    expect(searchPlaceholder({ isLanding: false, documentCount: 10 })).toBe(GENERIC);
  });

  test('uses the greeting, trimmed, on the landing page', () => {
    setWidth(1400);

    expect(searchPlaceholder({ isLanding: true, greetingMessage: GREETING, datasetName: 'UNEG', documentCount: 5 })).toBe(
      'Ask about school meals',
    );
  });

  test('ignores the greeting once results are showing, or when it is blank', () => {
    setWidth(1400);

    expect(searchPlaceholder({ isLanding: false, greetingMessage: GREETING })).toBe(GENERIC);
    expect(searchPlaceholder({ isLanding: true, greetingMessage: '   ' })).toBe(GENERIC);
  });

  test('is short on a phone, greeting or not', () => {
    setWidth(768);

    expect(searchPlaceholder({ isLanding: true, greetingMessage: GREETING, datasetName: 'UNEG', documentCount: 5 })).toBe(
      'Explore ...',
    );
  });
});

describe('SearchButtonText', () => {
  test('says Search when no search is running', () => {
    const { container } = render(<button><SearchButtonText loading={false} /></button>);

    expect(container.textContent).toBe('Search');
  });

  test('spells Searching... one letter at a time', () => {
    const { container } = render(<button><SearchButtonText loading /></button>);

    expect(container.textContent).toBe('Searching...');
    expect(container.querySelectorAll('.wave-char')).toHaveLength('Searching...'.length);
  });
});
