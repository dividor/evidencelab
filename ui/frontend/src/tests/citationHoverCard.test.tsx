import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CitedMarkdown } from '../components/citations/CitedContent';
import { SourceReference } from '../types/api';

// What the API's /translate would answer; each test sets it.
const requestTranslationMock = vi.fn<
  (text: string, lang: string, source?: string) => Promise<string>
>();
const TRANSLATION_FAILED = 'Translation failed. Please try again.';

const translateFetch = async (_url: RequestInfo | URL, init?: RequestInit) => {
  const sent = JSON.parse(String(init?.body));
  try {
    const translated = await requestTranslationMock(
      sent.text, sent.target_language, sent.source_language,
    );
    return { ok: true, status: 200, json: async () => ({ translated_text: translated }) };
  } catch (error) {
    return { ok: false, status: 502, json: async () => ({ detail: (error as Error).message }) };
  }
};

const source: SourceReference = {
  chunkId: 'c1',
  docId: 'd1',
  title: 'Doc One',
  text: 'First line ^1 of the excerpt.\nSecond line continues.',
  score: 0.5,
  page: 4,
  index: 1,
  headings: [],
};

const claimSource: SourceReference = {
  ...source,
  text: 'The GoK  commitment to  education is articulated in the Constitution [^56] .',
  claimMatches: [
    {
      claim: 'a key finding',
      matches: [
        { start: 0, end: 31, matchedText: 'The GoK commitment to education' },
      ],
    },
  ],
};

const AI_SUMMARY_CITATION = '.ai-summary-citation';
const HOVER_CARD = '.citation-hover-card';
const HOVER_EXCERPT = '.citation-hover-excerpt';
const FRENCH_TITLE = '[fr] Doc One';
const SPANISH_TITLE = '[es] Doc One';
const FRENCH = { target: { value: 'fr' } };
const HIGHLIGHTING_RELEVANT_TEXT = 'Highlighting relevant text …';

describe('inline citation hover card', () => {
  test('renders the excerpt with the same formatter Search uses', () => {
    const { container } = render(<CitedMarkdown content="A key finding [1]." sources={[source]} />);

    const badge = container.querySelector(AI_SUMMARY_CITATION) as HTMLElement;
    expect(badge).not.toBeNull();
    fireEvent.mouseEnter(badge);

    // Card shows the document title + page…
    expect(screen.getByText('Doc One')).toBeInTheDocument();
    expect(screen.getByText('Page 4')).toBeInTheDocument();

    // …and the excerpt is rendered through Search's parseAndRenderSuperscripts,
    // which wraps it in a .formatted-text-block (not raw text), so the two match.
    const excerpt = document.querySelector(HOVER_EXCERPT);
    expect(excerpt).not.toBeNull();
    expect(excerpt!.querySelector('.formatted-text-block')).not.toBeNull();
    expect(screen.queryByText(HIGHLIGHTING_RELEVANT_TEXT)).toBeNull();
  });

  test('marks the span supporting the hovered claim and tidies the chunk', () => {
    const { container } = render(
      <CitedMarkdown content="A key finding [1]." sources={[claimSource]} />,
    );
    fireEvent.mouseEnter(container.querySelector(AI_SUMMARY_CITATION) as HTMLElement);

    const excerpt = document.querySelector(HOVER_EXCERPT) as HTMLElement;
    const mark = excerpt.querySelector('mark');
    expect(mark).not.toBeNull();
    expect(mark!.textContent).toContain('commitment to education');
    // Footnote markers and PDF double-spacing are cleaned up for reading.
    expect(excerpt.textContent).not.toContain('[^56]');
    expect(excerpt.textContent).not.toMatch(/ {2,}/);
  });

  test('shows a spinner only while an actual highlight request is pending', async () => {
    let complete = () => { throw new Error('Highlight request did not start'); };
    const request = vi.fn(() => new Promise<void>(resolve => { complete = resolve; }));
    const { container } = render(
      <CitedMarkdown content="A key finding [1]." sources={[source]} onRequestHighlight={request} />,
    );
    fireEvent.mouseOver(container.querySelector(AI_SUMMARY_CITATION) as HTMLElement);
    expect(screen.getByText(HIGHLIGHTING_RELEVANT_TEXT)).toBeVisible();
    expect(request).toHaveBeenCalledTimes(1);

    await act(async () => complete());
    expect(screen.queryByText(HIGHLIGHTING_RELEVANT_TEXT)).toBeNull();
    expect(screen.getByText('Doc One')).toBeVisible();
  });
});

const sectionSource: SourceReference = {
  ...source,
  text: '-- Findings > Education --\nEnrolment rose in every district.',
};

const openCard = (sources: SourceReference[] = [sectionSource]) => {
  const view = render(<CitedMarkdown content="A key finding [1]." sources={sources} />);
  fireEvent.mouseOver(view.container.querySelector(AI_SUMMARY_CITATION) as HTMLElement);
  return view;
};

const languagePicker = () => screen.getByRole('combobox', { name: 'Language' });

describe('citation hover card translation', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    requestTranslationMock.mockReset();
    requestTranslationMock.mockImplementation(async (text, lang) => `[${lang}] ${text}`);
    global.fetch = translateFetch as unknown as typeof fetch;
  });

  afterEach(() => {
    global.fetch = originalFetch;
    vi.useRealTimers();
  });

  test('offers the language dropdown, showing the original first', () => {
    openCard();

    expect(languagePicker()).toHaveValue('en');
    expect(screen.getByRole('option', { name: 'French' })).toBeInTheDocument();
    expect(requestTranslationMock).not.toHaveBeenCalled();
  });

  test('translates the title, section and passage into the chosen language', async () => {
    openCard();
    fireEvent.change(languagePicker(), FRENCH);

    expect(await screen.findByText(FRENCH_TITLE)).toBeVisible();
    expect(screen.getByText('[fr] Findings > Education')).toBeVisible();
    const excerpt = document.querySelector(HOVER_EXCERPT) as HTMLElement;
    expect(excerpt.textContent).toContain('[fr] Enrolment rose in every district.');
    expect(languagePicker()).toHaveValue('fr');
    // The provider detects the source language: a citation does not carry it.
    expect(requestTranslationMock).toHaveBeenCalledWith('Doc One', 'fr', undefined);
    expect(requestTranslationMock).toHaveBeenCalledWith(
      'Enrolment rose in every district.', 'fr', undefined,
    );
    expect(requestTranslationMock).toHaveBeenCalledWith('Findings > Education', 'fr', undefined);
  });

  test('choosing English again restores the original text', async () => {
    openCard();
    fireEvent.change(languagePicker(), FRENCH);
    await screen.findByText(FRENCH_TITLE);

    fireEvent.change(languagePicker(), { target: { value: 'en' } });

    expect(screen.getByText('Doc One')).toBeVisible();
    expect(screen.getByText('Findings > Education')).toBeVisible();
    expect(screen.queryByText(FRENCH_TITLE)).toBeNull();
    expect(languagePicker()).toHaveValue('en');
  });

  test('drops the claim highlight on translated text', async () => {
    openCard([claimSource]);
    expect(document.querySelector(`${HOVER_EXCERPT} mark`)).not.toBeNull();

    fireEvent.change(languagePicker(), { target: { value: 'es' } });
    await screen.findByText(SPANISH_TITLE);

    expect(document.querySelector(`${HOVER_EXCERPT} mark`)).toBeNull();
  });

  test('a failed translation shows the reason and keeps the original', async () => {
    requestTranslationMock.mockRejectedValue(new Error(TRANSLATION_FAILED));
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    openCard();
    fireEvent.change(languagePicker(), FRENCH);

    expect(await screen.findByRole('alert')).toHaveTextContent(TRANSLATION_FAILED);
    expect(screen.getByText('Doc One')).toBeVisible();
    expect(languagePicker()).toHaveValue('en');
    consoleError.mockRestore();
  });

  test('a slow answer does not replace the language chosen after it', async () => {
    const pending: Array<() => void> = [];
    requestTranslationMock.mockImplementation((text, lang) =>
      lang === 'fr'
        ? new Promise<string>((resolve) => pending.push(() => resolve(`[fr] ${text}`)))
        : Promise.resolve(`[${lang}] ${text}`),
    );
    openCard();
    fireEvent.change(languagePicker(), FRENCH);
    // The dropdown is covered while French is fetched; a card showing the same
    // passage elsewhere can still ask for another language.
    fireEvent.change(
      document.querySelector(`${HOVER_CARD} select`) as HTMLSelectElement,
      { target: { value: 'es' } },
    );
    await screen.findByText(SPANISH_TITLE);

    await act(async () => pending.forEach((resolve) => resolve()));

    expect(screen.getByText(SPANISH_TITLE)).toBeVisible();
    expect(screen.queryByText(FRENCH_TITLE)).toBeNull();
  });

  test('stays open while the language list is open, then closes as usual', async () => {
    vi.useFakeTimers();
    openCard();
    const card = document.querySelector(HOVER_CARD) as HTMLElement;

    // Opening the list draws it outside the card, so the pointer leaves.
    fireEvent.pointerDown(languagePicker());
    fireEvent.mouseLeave(card);
    act(() => { vi.advanceTimersByTime(500); });
    expect(document.querySelector(HOVER_CARD)).not.toBeNull();

    // Back on the card after choosing: leaving now closes it.
    await act(async () => {
      fireEvent.change(languagePicker(), FRENCH);
    });
    fireEvent.mouseMove(card);
    fireEvent.mouseLeave(card);
    act(() => { vi.advanceTimersByTime(500); });
    expect(document.querySelector(HOVER_CARD)).toBeNull();
  });

  test('a press outside closes a card the language list was holding open', () => {
    openCard();
    fireEvent.pointerDown(languagePicker());

    fireEvent.pointerDown(document.body);

    expect(document.querySelector(HOVER_CARD)).toBeNull();
  });

  test('keeps the translation when the card is reopened', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { container } = openCard();
    fireEvent.change(languagePicker(), FRENCH);
    await waitFor(() => expect(screen.getByText(FRENCH_TITLE)).toBeVisible());

    fireEvent.mouseLeave(document.querySelector(HOVER_CARD) as HTMLElement);
    act(() => { vi.advanceTimersByTime(500); });
    expect(document.querySelector(HOVER_CARD)).toBeNull();

    fireEvent.mouseOver(container.querySelector(AI_SUMMARY_CITATION) as HTMLElement);
    expect(screen.getByText(FRENCH_TITLE)).toBeVisible();
    expect(requestTranslationMock).toHaveBeenCalledTimes(3);
  });
});
