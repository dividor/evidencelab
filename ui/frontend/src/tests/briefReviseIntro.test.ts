import type { Mock } from 'vitest';
import { requestBriefRevise } from '../utils/briefStream';

vi.mock('../config', () => ({ __esModule: true, default: '/api', API_KEY: undefined }));

const SUBS = ['Enrolment and attendance', 'Learning outcomes'];

describe('requestBriefRevise sub-sections', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const bodyOf = async (extra: Record<string, unknown>) => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({}) });
    global.fetch = fetchMock as unknown as typeof fetch;
    await expect(
      requestBriefRevise({ apiBaseUrl: '/api', dataSource: 'wfp', content: 'c', instruction: 'i', ...extra }),
    ).rejects.toThrow();
    return JSON.parse(fetchMock.mock.calls[0][1].body);
  };

  test('an introduction revise sends its sub-headings', async () => {
    expect((await bodyOf({ introducesSubSections: SUBS })).introduces_sub_sections).toEqual(SUBS);
  });

  test('any other revise sends none', async () => {
    expect((await bodyOf({})).introduces_sub_sections).toBeNull();
    expect((await bodyOf({ introducesSubSections: [] })).introduces_sub_sections).toBeNull();
  });
});

describe('requestBriefRevise voice', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const reviseWith = (fetchMock: Mock, extra: Record<string, unknown> = {}) => {
    global.fetch = fetchMock as unknown as typeof fetch;
    return requestBriefRevise({ apiBaseUrl: '/api', dataSource: 'wfp', content: 'c', instruction: 'i', ...extra });
  };

  test('sends the profile id, never its text', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ content: 'done' }) });
    await reviseWith(fetchMock, { voiceProfileId: 'voice-1' });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.voice_profile_id).toBe('voice-1');
    expect(body).not.toHaveProperty('voice_instructions');
  });

  test("shows the API's reason when it refuses the profile", async () => {
    const reason = 'This section’s voice & tone profile, “Board memo”, is not shared with you.';
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 400, json: async () => ({ detail: reason }) });
    await expect(reviseWith(fetchMock, { voiceProfileId: 'voice-1' })).rejects.toThrow(reason);
  });
});
