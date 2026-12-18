import {
  TRANSLATION_FAILED_MESSAGE,
  TranslationRequestError,
  requestTranslation,
  translateHeadings,
  translateParts,
  translationErrorMessage,
} from '../translation';

const jsonResponse = (status: number, body: unknown) => ({
  ok: status < 400,
  status,
  json: vi.fn().mockResolvedValue(body),
});

describe('requestTranslation', () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  test('resolves with the translation the API returns', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(200, { translated_text: 'Bonjour le monde' })
    );
    global.fetch = fetchMock as unknown as typeof fetch;

    await expect(requestTranslation('Hello world', 'fr', 'en')).resolves.toBe(
      'Bonjour le monde'
    );
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/translate$/);
    expect(JSON.parse(init.body)).toEqual({
      text: 'Hello world',
      target_language: 'fr',
      source_language: 'en',
    });
  });

  test('rejects with the API message when the translation failed (502)', async () => {
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse(502, { detail: 'Translation failed. Please try again.' })
    ) as unknown as typeof fetch;

    const error = await requestTranslation('Hello', 'fr').catch((e) => e);

    expect(error).toBeInstanceOf(TranslationRequestError);
    expect(error.message).toBe('Translation failed. Please try again.');
  });

  test('rejects with the API message when translation is switched off (501)', async () => {
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse(501, { detail: 'Translation is disabled on this deployment' })
    ) as unknown as typeof fetch;

    await expect(requestTranslation('Hello', 'fr')).rejects.toThrow(
      'Translation is disabled on this deployment'
    );
  });

  test('rejects with the plain message when the error has no readable message', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      json: vi.fn().mockRejectedValue(new SyntaxError('Unexpected token <')),
    }) as unknown as typeof fetch;

    await expect(requestTranslation('Hello', 'fr')).rejects.toThrow(
      TRANSLATION_FAILED_MESSAGE
    );
  });

  test('rejects with the plain message when the request never reaches the API', async () => {
    global.fetch = vi
      .fn()
      .mockRejectedValue(new TypeError('Failed to fetch')) as unknown as typeof fetch;
    vi.spyOn(console, 'error').mockImplementation(() => undefined);

    await expect(requestTranslation('Hello', 'fr')).rejects.toThrow(
      TRANSLATION_FAILED_MESSAGE
    );
  });
});

describe('translationErrorMessage', () => {
  test('uses the message of a failed translation request', () => {
    expect(translationErrorMessage(new TranslationRequestError('Not now'))).toBe('Not now');
  });

  test('uses the plain message for any other error', () => {
    expect(translationErrorMessage(new Error('internal detail'))).toBe(
      TRANSLATION_FAILED_MESSAGE
    );
  });
});

describe('translateParts', () => {
  const originalFetch = global.fetch;

  const echoFetch = () => {
    const fetchMock = vi.fn(async (_url: string, init: { body: string }) => {
      const sent = JSON.parse(init.body);
      return jsonResponse(200, {
        translated_text: `[${sent.target_language}] ${sent.text}`,
      });
    });
    global.fetch = fetchMock as unknown as typeof fetch;
    return fetchMock;
  };

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  test('translates the title, the text and the section path as one line', async () => {
    const fetchMock = echoFetch();

    await expect(
      translateParts(
        { title: 'Doc', text: 'Body', headings: ['Findings', 'Education'] },
        'fr',
        'en'
      )
    ).resolves.toEqual({
      title: '[fr] Doc',
      text: '[fr] Body',
      headings: '[fr] Findings > Education',
    });
    const sent = fetchMock.mock.calls.map(([, init]) => JSON.parse(init.body));
    expect(sent).toHaveLength(3);
    expect(sent.every((body) => body.source_language === 'en')).toBe(true);
  });

  test('sends no request for an excerpt without headings', async () => {
    const fetchMock = echoFetch();

    const translated = await translateParts({ title: 'Doc', text: 'Body', headings: [] }, 'es');

    expect(translated.headings).toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await expect(translateHeadings([], 'es')).resolves.toBeUndefined();
  });

  test('fails as a whole when one part fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse(502, { detail: TRANSLATION_FAILED_MESSAGE })
    ) as unknown as typeof fetch;

    await expect(
      translateParts({ title: 'Doc', text: 'Body', headings: [] }, 'fr')
    ).rejects.toThrow(TRANSLATION_FAILED_MESSAGE);
  });
});
