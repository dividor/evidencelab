import { isLikelyNonAnswer, researchBriefSection, sectionPromptParts } from '../utils/briefStream';

// The section research prompt is written by the API from these parts
// (ui/backend/services/brief_section_prompt.py, tested in
// tests/unit/test_brief_section_prompt.py); the browser only collects them.

const HEADING = 'What the evidence shows';

const OUTLINE = [
  { title: 'Context and scope', level: 1 },
  { title: HEADING, level: 1, content: 'Cash transfers improved food consumption [1].' },
  { title: 'Effectiveness', level: 1 },
];

describe('sectionPromptParts', () => {
  test('a generated section sends its place in the outline and its guidance', () => {
    expect(
      sectionPromptParts({
        outline: OUTLINE,
        currentIndex: 2,
        briefTopic: 'cash transfers',
        briefInstructions: 'prioritise RCTs since 2018',
        context: 'emphasise rural areas',
        voiceProfileId: 'voice-1',
      }),
    ).toEqual({
      outline: OUTLINE,
      current: 2,
      mode: 'generate',
      topic: 'cash transfers',
      instructions: 'prioritise RCTs since 2018',
      focus: 'emphasise rural areas',
      draft: undefined,
      instruction: undefined,
      published_after: undefined,
      voice_profile_id: 'voice-1',
    });
  });

  test('an update sends the current draft, its instruction and the date cutoff', () => {
    const parts = sectionPromptParts({
      outline: OUTLINE,
      currentIndex: 1,
      mode: 'update',
      existingContent: 'Enrolment rose sharply [1].',
      instruction: 'prioritise enforcement',
      publishedAfterIso: '2023-05-01T00:00:00.000Z',
    });
    expect(parts).toMatchObject({
      mode: 'update',
      draft: 'Enrolment rose sharply [1].',
      instruction: 'prioritise enforcement',
      published_after: '2023-05-01T00:00:00.000Z',
    });
  });

  test('a generated section never sends a draft', () => {
    const parts = sectionPromptParts({ outline: OUTLINE, currentIndex: 0, existingContent: 'old text' });
    expect(parts.draft).toBeUndefined();
  });

  test('empty parts are left out', () => {
    const parts = sectionPromptParts({
      outline: OUTLINE,
      currentIndex: 0,
      briefTopic: '',
      briefInstructions: null,
      voiceProfileId: '',
    });
    expect(JSON.parse(JSON.stringify(parts))).toEqual({ outline: OUTLINE, current: 0, mode: 'generate' });
  });
});

describe('researchBriefSection request', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  test('sends the heading as the question and a long draft as its own field', async () => {
    const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 500, statusText: 'x' });
    global.fetch = fetchMock as unknown as typeof fetch;
    const draft = 'Attendance rose [1]. '.repeat(400);
    await researchBriefSection({
      apiBaseUrl: '/api',
      dataSource: 'wfp',
      heading: HEADING,
      outline: OUTLINE,
      currentIndex: 1,
      mode: 'update',
      existingContent: draft,
      voiceProfileId: 'voice-1',
      handlers: {
        onActivity: jest.fn(),
        onProgress: jest.fn(),
        onToken: jest.fn(),
        onSources: jest.fn(),
        onDone: jest.fn(),
        onError: jest.fn(),
      },
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    // The question stays short; the API's 5,000-character limit on it holds.
    expect(body.query).toBe(HEADING);
    expect(body.brief_section.draft).toBe(draft);
    // The API looks the profile up; the page never sends its text.
    expect(body.brief_section.voice_profile_id).toBe('voice-1');
    expect(body.brief_section).not.toHaveProperty('voice_instructions');
    expect(body.brief_section.current).toBe(1);
    expect(body.brief_section.outline).toEqual(OUTLINE);
  });

  test('a completed stream with no verified section reports a failure without a draft', async () => {
    const read = jest.fn()
      .mockResolvedValueOnce({
        done: false,
        value: new TextEncoder().encode('data: {"type":"done","section_written":false}\n\n'),
      })
      .mockResolvedValueOnce({ done: true });
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => ({ read }) },
    });
    const handlers = {
      onActivity: jest.fn(),
      onProgress: jest.fn(),
      onToken: jest.fn(),
      onSources: jest.fn(),
      onDone: jest.fn(),
      onError: jest.fn(),
    };
    await researchBriefSection({
      apiBaseUrl: '/api',
      dataSource: 'wfp',
      heading: HEADING,
      outline: OUTLINE,
      currentIndex: 1,
      handlers,
    });
    expect(handlers.onError).toHaveBeenCalledWith('Research did not produce a verified section.');
    expect(handlers.onDone).not.toHaveBeenCalled();
    expect(handlers.onProgress).not.toHaveBeenCalledWith(100);
    expect(handlers.onActivity).not.toHaveBeenCalledWith(expect.objectContaining({ tag: 'DONE' }));
  });

  test('a section that was not written shows the reason the API gives', async () => {
    const reason = 'Nothing was written: the search found 78 passages, and none fit this '
      + "section's instructions. Check that the section's guidance matches the brief's topic and sources.";
    const done = { type: 'done', section_written: false, section_unwritten_reason: reason };
    const read = jest.fn()
      .mockResolvedValueOnce({
        done: false,
        value: new TextEncoder().encode(`data: ${JSON.stringify(done)}\n\n`),
      })
      .mockResolvedValueOnce({ done: true });
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => ({ read }) },
    });
    const handlers = {
      onActivity: jest.fn(),
      onProgress: jest.fn(),
      onToken: jest.fn(),
      onSources: jest.fn(),
      onDone: jest.fn(),
      onError: jest.fn(),
    };
    await researchBriefSection({
      apiBaseUrl: '/api',
      dataSource: 'wfp',
      heading: HEADING,
      outline: OUTLINE,
      currentIndex: 1,
      handlers,
    });
    expect(handlers.onError).toHaveBeenCalledTimes(1);
    expect(handlers.onError).toHaveBeenCalledWith(reason);
    expect(handlers.onDone).not.toHaveBeenCalled();
  });
});

describe('isLikelyNonAnswer', () => {
  const SCOUT =
    "Alright, partner, I'm sendin' out a scout to rustle up some facts. Once that " +
    "information comes back, I'll be able to pen that section for ya.";

  test('flags short citationless narration when sources were read', () => {
    expect(isLikelyNonAnswer(SCOUT, 12)).toBe(true);
  });

  test('accepts real sections with citations', () => {
    expect(isLikelyNonAnswer('School meals improved attendance [1]. More [2].', 12)).toBe(false);
  });

  test('accepts substantial citationless text (e.g. a long intro)', () => {
    expect(isLikelyNonAnswer('x'.repeat(900), 12)).toBe(false);
  });

  test('does not flag when few sources were read', () => {
    expect(isLikelyNonAnswer(SCOUT, 0)).toBe(false);
  });

  test('flags empty content regardless', () => {
    expect(isLikelyNonAnswer('', 0)).toBe(true);
  });
});
