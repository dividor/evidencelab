import { act, renderHook } from '@testing-library/react';
import { PROMPT_MAX_CHARS } from '../components/brief/briefTypes';
import { useBrief } from '../components/brief/useBrief';

jest.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  API_KEY: undefined,
  USER_MODULE: false,
}));
jest.mock('../components/brief/briefCitationsApi', () =>
  require('./helpers/fakeBriefCitations').fakeCitationsApi(),
);

const mockStream = jest.fn();
jest.mock('../utils/assistantStream', () => ({
  __esModule: true,
  ...jest.requireActual('../utils/assistantStream'),
  streamAssistantChat: (...args: unknown[]) => mockStream(...args),
}));
const mockOutline = jest.fn();
jest.mock('../utils/briefStream', () => ({
  __esModule: true,
  ...jest.requireActual('../utils/briefStream'),
  requestBriefOutline: (...args: unknown[]) => mockOutline(...args),
}));

const TOPIC = 'School meals';

const generate = async (instructions: string) => {
  const hook = renderHook(() => useBrief({ apiBaseUrl: '/api', dataSource: 'wfp' }));
  act(() => {
    hook.result.current.setQuery(TOPIC);
    hook.result.current.setInstructions(instructions);
  });
  await act(async () => {
    await hook.result.current.generateOutline();
  });
  return { request: mockStream.mock.calls[0][0], error: hook.result.current.error };
};

describe('the library survey before an outline', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
    mockStream.mockResolvedValue(undefined);
    mockOutline.mockResolvedValue({ title: TOPIC, headings: [{ title: 'Context', level: 1 }] });
  });

  test('instructions at the limit go in their own field, so the question stays short', async () => {
    const instructions = 'x'.repeat(PROMPT_MAX_CHARS);
    const { request } = await generate(instructions);
    expect(request.query).toBe(TOPIC);
    expect(request.briefSurvey).toEqual({ topic: TOPIC, instructions });
  });

  test('no instructions are sent when there are none', async () => {
    const { request } = await generate('');
    expect(request.briefSurvey).toEqual({ topic: TOPIC });
  });

  test('a failed survey is reported before the outline writer can run', async () => {
    const message = 'The library survey failed.';
    mockStream.mockImplementationOnce(async ({ handlers }) => handlers.onError(message));

    const { error } = await generate('');

    expect(error).toBe(message);
    expect(mockOutline).not.toHaveBeenCalled();
  });
});

describe('the survey uses the new brief sources', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
    mockStream.mockResolvedValue(undefined);
    mockOutline.mockResolvedValue({ title: TOPIC, headings: [{ title: 'Context', level: 1 }] });
  });

  test('sources chosen in the New brief dialog go with the survey', async () => {
    const sources = { version: 1 as const, values: { country: ['Benin'] }, ranges: {} };
    const hook = renderHook(() => useBrief({ apiBaseUrl: '/api', dataSource: 'wfp' }));
    act(() => hook.result.current.setQuery(TOPIC));
    await act(async () => {
      await hook.result.current.generateOutline({ sourceFilters: sources });
    });
    expect(mockStream.mock.calls[0][0].briefSurvey).toEqual({ topic: TOPIC, source_filters: sources });
  });

  test('settings chosen in the New brief dialog go with the survey', async () => {
    const settings = {
      version: 1 as const,
      denseWeight: 0.8,
      keywordBoostShortQueries: true,
      rerank: false,
      recencyBoost: false,
      recencyWeight: 0.15,
      recencyScaleDays: 365,
      fieldBoost: true,
      fieldBoostFields: { country: 1 },
      wideSearch: false,
      wideGroupSize: 5,
      wideLimit: 20,
      minChunkSize: 100,
      sectionTypes: ['findings'],
    };
    const hook = renderHook(() => useBrief({ apiBaseUrl: '/api', dataSource: 'wfp' }));
    act(() => hook.result.current.setQuery(TOPIC));
    await act(async () => {
      await hook.result.current.generateOutline({ briefSettings: settings });
    });
    expect(mockStream.mock.calls[0][0].briefSurvey.search_settings).toEqual(settings);
  });
});
