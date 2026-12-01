import { streamAssistantChat } from '../utils/assistantStream';

jest.mock('../config', () => ({ __esModule: true, default: '/api', API_KEY: undefined }));

describe('streamAssistantChat search_settings payload', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const captureBody = async (searchSettings: Record<string, unknown>) => {
    const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 500, statusText: 'nope', text: async () => '' });
    global.fetch = fetchMock as unknown as typeof fetch;
    const handlers = {
      onPhase: jest.fn(), onPlan: jest.fn(), onSearchStatus: jest.fn(), onToken: jest.fn(),
      onSources: jest.fn(), onDone: jest.fn(), onError: jest.fn(),
    };
    try {
      await streamAssistantChat({ apiBaseUrl: '/api', query: 'q', dataSource: 'wfp', searchSettings, handlers } as any);
    } catch {
      // the fake response is not a stream; only the request matters here
    }
    expect(fetchMock).toHaveBeenCalled();
    return JSON.parse(fetchMock.mock.calls[0][1].body);
  };

  test('forwards wide search settings to the assistant and brief searches', async () => {
    const body = await captureBody({ denseWeight: 0.9, wideSearch: true, wideGroupSize: 3, wideLimit: 10 });
    expect(body.search_settings).toMatchObject({ dense_weight: 0.9, wide_search: true, wide_group_size: 3, wide_limit: 10 });
  });

  test('forwards the model combo reranker cap and embedding model', async () => {
    const body = await captureBody({ rerankModelPageSize: 10, embeddingModel: 'e5_large' });
    expect(body.search_settings).toEqual({ rerank_model_page_size: 10, embedding_model: 'e5_large' });
  });

  test('omits the combo keys when the combo has none', async () => {
    const body = await captureBody({ denseWeight: 0.9, rerankModelPageSize: null, embeddingModel: null });
    expect(body.search_settings).toEqual({ dense_weight: 0.9 });
  });

  test('omits wide keys when not set', async () => {
    const body = await captureBody({ denseWeight: 0.9 });
    expect(body.search_settings).toEqual({ dense_weight: 0.9 });
  });
});

describe('streamAssistantChat brief sources', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const bodyOf = async (extra: Record<string, unknown>) => {
    const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 500, statusText: 'nope', text: async () => '' });
    global.fetch = fetchMock as unknown as typeof fetch;
    const handlers = {
      onPhase: jest.fn(), onPlan: jest.fn(), onSearchStatus: jest.fn(), onToken: jest.fn(),
      onSources: jest.fn(), onDone: jest.fn(), onError: jest.fn(),
    };
    try {
      await streamAssistantChat({ apiBaseUrl: '/api', query: 'q', dataSource: 'wfp', handlers, ...extra } as any);
    } catch {
      // only the request matters here
    }
    return JSON.parse(fetchMock.mock.calls[0][1].body);
  };

  test('section research names the saved brief, so the API applies its sources', async () => {
    expect((await bodyOf({ briefId: 'brief-1' })).brief_id).toBe('brief-1');
    expect((await bodyOf({})).brief_id).toBeUndefined();
  });

  test('the survey before an outline carries the new brief sources and settings', async () => {
    const sources = { version: 1, values: { country: ['Benin'] }, ranges: {} };
    const settings = { version: 1, rerank: false, sectionTypes: ['findings'] };
    const body = await bodyOf({
      briefSurvey: { topic: 'Benin', source_filters: sources, search_settings: settings },
    });
    expect(body.brief_survey).toEqual({ topic: 'Benin', source_filters: sources, search_settings: settings });
  });

  test('the done event hands on the settings a section was written with', async () => {
    const used = { rerank: false, sectionTypes: ['findings'] };
    const event = `data: ${JSON.stringify({
      type: 'done',
      briefSourceFilters: ['Country: Benin'],
      briefSearchSettings: used,
    })}\n\n`;
    const chunks = [new TextEncoder().encode(event)];
    const reader = {
      read: async () => (chunks.length ? { value: chunks.shift(), done: false } : { value: undefined, done: true }),
    };
    global.fetch = jest.fn().mockResolvedValue({ ok: true, body: { getReader: () => reader } }) as unknown as typeof fetch;
    const onDone = jest.fn();
    const handlers = {
      onPhase: jest.fn(), onPlan: jest.fn(), onSearchStatus: jest.fn(), onToken: jest.fn(),
      onSources: jest.fn(), onDone, onError: jest.fn(),
    };
    await streamAssistantChat({ apiBaseUrl: '/api', query: 'q', dataSource: 'wfp', handlers } as any);
    expect(onDone).toHaveBeenCalledWith(
      expect.objectContaining({ briefSourceFilters: ['Country: Benin'], briefSearchSettings: used }),
    );
  });
});
