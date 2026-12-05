import type { Mock } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import axios from 'axios';
import {
  BRIEF_INTRO,
  introChildTitles,
  researchOrder,
  sectionTargetWords,
  subSectionTitles,
} from '../components/brief/briefIntro';
import { useBrief } from '../components/brief/useBrief';
import { streamAssistantChat } from '../utils/assistantStream';

vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  SEARCH_SEMANTIC_HIGHLIGHTS: false,
  API_KEY: undefined,
  USER_MODULE: false,
}));
vi.mock('../components/brief/briefCitationsApi', async () =>
  (await import('./helpers/fakeBriefCitations')).fakeCitationsApi(),
);
vi.mock('axios', () => ({
  __esModule: true,
  default: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

const mockResearchSection = vi.fn();
const mockRequestRevise = vi.fn();
vi.mock('../utils/briefStream', async () => ({
  __esModule: true,
  ...(await vi.importActual('../utils/briefStream')),
  researchBriefSection: (...args: unknown[]) => mockResearchSection(...args),
  requestBriefRevise: (...args: unknown[]) => mockRequestRevise(...args),
}));

const INTRO = 'Education outcomes';
const SUBS = ['Enrolment and attendance', 'Learning outcomes'];
const LEAF = 'Costs';
const OUTLINE = [
  { id: 'a', title: INTRO, level: 1 },
  { id: 'a1', title: SUBS[0], level: 2 },
  { id: 'a2', title: SUBS[1], level: 2 },
  { id: 'b', title: LEAF, level: 1 },
];

const source = { chunkId: 'c1', docId: 'd1', title: 'Doc', text: 'x', score: 0.5, page: 1, index: 1 };
const CLEAN = `## ${INTRO}\n\nSchool feeding touches several education outcomes [1]. The sub-sections examine enrolment and learning.`;
const WITH_HEADINGS = `${CLEAN}\n\n### Enrolment\n\nEnrolment rose by 12% in Kenya [1].`;

// Each call answers with the next text in `texts` (the last one repeats).
const answersInTurn = (texts: string[]) => {
  let call = 0;
  return async ({ handlers }: { handlers: { onSources: Function; onDone: Function } }) => {
    const content = texts[Math.min(call, texts.length - 1)];
    call += 1;
    handlers.onSources([source]);
    handlers.onDone({ content, sources: [source] });
  };
};

describe('briefIntro helpers', () => {
  test('an assigned parent uses the full section length and keeps its children in the outline', () => {
    const outline = [{ ...OUTLINE[0], guidance: 'Compare the distribution by intervention.' }, ...OUTLINE.slice(1)];
    expect(subSectionTitles(outline, 'a')).toEqual(SUBS);
    expect(introChildTitles(OUTLINE, 'a')).toEqual(SUBS);
    expect(introChildTitles(OUTLINE, 'a', 'Compare categories.')).toEqual([]);
    expect(sectionTargetWords(null, introChildTitles(outline, 'a'), 700)).toBe(700);
  });

  test('a top-level heading introduces the sub-headings that follow it', () => {
    expect(subSectionTitles(OUTLINE, 'a')).toEqual(SUBS);
    expect(subSectionTitles(OUTLINE, 'a1')).toEqual([]);
    expect(subSectionTitles(OUTLINE, 'b')).toEqual([]);
    expect(subSectionTitles(OUTLINE, 'missing')).toEqual([]);
  });

  test('a sub-heading cleared of its title is left out, so the request stays valid', () => {
    const outline = [
      { id: 'a', title: INTRO, level: 1 },
      { id: 'a1', title: '   ', level: 2 },
      { id: 'a2', title: SUBS[1], level: 2 },
    ];
    expect(subSectionTitles(outline, 'a')).toEqual([SUBS[1]]);
  });

  test("the section's own length wins, then the document target, then the introduction default", () => {
    expect(sectionTargetWords(500, SUBS, 350, 120)).toBe(500);
    expect(sectionTargetWords(null, SUBS, 350, 120)).toBe(350);
    expect(sectionTargetWords(undefined, SUBS, null, 120)).toBe(120);
    expect(sectionTargetWords(null, SUBS, 100, 120)).toBe(100);
    expect(sectionTargetWords(null, [], 350, 120)).toBe(350);
    expect(sectionTargetWords(null, [], null, 120)).toBeNull();
  });

  test('the default introduction length come from config.json', () => {
    expect(BRIEF_INTRO).toEqual({ target_words: 120 });
  });

  test('a whole-brief run writes sub-sections before their introduction', () => {
    expect(researchOrder(OUTLINE)).toEqual(['a1', 'a2', 'a', 'b']);
    expect(
      researchOrder([
        { id: 'x', title: 'Orphan', level: 2 },
        { id: 'y', title: 'Top', level: 1 },
      ]),
    ).toEqual(['x', 'y']);
  });


});

describe('introduction requests', () => {
  const originalFetch = global.fetch;
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const captureFetchBody = async (run: () => Promise<unknown>) => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({}), text: async () => '' });
    global.fetch = fetchMock as unknown as typeof fetch;
    try {
      await run();
    } catch {
      // the fake response fails; only the request matters here
    }
    return JSON.parse(fetchMock.mock.calls[0][1].body);
  };

  const handlers = {
    onPhase: vi.fn(), onPlan: vi.fn(), onSearchStatus: vi.fn(), onToken: vi.fn(),
    onSources: vi.fn(), onDone: vi.fn(), onError: vi.fn(),
  };

  test('research sends the sub-headings, and omits the field otherwise', async () => {
    const withSubs = await captureFetchBody(() =>
      streamAssistantChat({ apiBaseUrl: '/api', query: 'q', deepResearch: true, introducesSubSections: SUBS, handlers } as any),
    );
    const without = await captureFetchBody(() =>
      streamAssistantChat({ apiBaseUrl: '/api', query: 'q', deepResearch: true, handlers } as any),
    );
    expect(withSubs.introduces_sub_sections).toEqual(SUBS);
    expect(without).not.toHaveProperty('introduces_sub_sections');
  });
});

describe('useBrief introduction sections', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    // Every mock is reset before each test (mockReset in vitest.config.ts);
    // re-arm the activity post.
    (axios.post as Mock).mockResolvedValue({ data: {} });
    mockResearchSection.mockImplementation(answersInTurn([CLEAN]));
    mockRequestRevise.mockResolvedValue(CLEAN);
  });

  const briefWithIntro = () => {
    const hook = renderHook(() => useBrief({ apiBaseUrl: '/api', dataSource: 'wfp' }));
    act(() => {
      hook.result.current.startFromTemplate('School feeding', [
        { title: INTRO, sub: false },
        { title: SUBS[0], sub: true },
        { title: SUBS[1], sub: true },
        { title: LEAF, sub: false },
      ]);
    });
    return hook;
  };
  const idOf = (hook: ReturnType<typeof briefWithIntro>, title: string) =>
    hook.result.current.sections.find((s) => s.title === title)!.id;
  const callFor = (title: string) =>
    mockResearchSection.mock.calls.map(([args]) => args).filter((a) => a.heading === title);

  test('an introduction is researched with its sub-headings at the document target', async () => {
    const hook = briefWithIntro();
    act(() => hook.result.current.setTargetWords(350));
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, INTRO), null);
    });
    const [intro] = callFor(INTRO);
    expect(intro.introducesSubSections).toEqual(SUBS);
    expect(intro.targetWords).toBe(350);
  });

  test('sub-sections and other top-level sections are unchanged', async () => {
    const hook = briefWithIntro();
    act(() => hook.result.current.setTargetWords(350));
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, SUBS[0]), null);
      await hook.result.current.regenerate(idOf(hook, LEAF), null);
    });
    for (const title of [SUBS[0], LEAF]) {
      const [call] = callFor(title);
      expect(call.introducesSubSections).toBeNull();
      expect(call.targetWords).toBe(350);
    }
  });

  test('the first generated draft keeps the headings supplied by the writer', async () => {
    mockResearchSection.mockImplementation(answersInTurn([WITH_HEADINGS]));
    const hook = briefWithIntro();
    await act(async () => { await hook.result.current.regenerate(idOf(hook, INTRO), null); });
    expect(callFor(INTRO)).toHaveLength(1);
    const intro = hook.result.current.sections.find((s) => s.title === INTRO)!;
    expect(intro.content).toBe(WITH_HEADINGS);
    expect(intro.introHeadingWarning).toBeUndefined();
  });

  test('a restated title heading alone does not trigger a re-run', async () => {
    const hook = briefWithIntro();
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, INTRO), null);
    });
    expect(callFor(INTRO)).toHaveLength(1);
  });

  test('a leaf section with headings is not re-run', async () => {
    mockResearchSection.mockImplementation(answersInTurn([WITH_HEADINGS]));
    const hook = briefWithIntro();
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, LEAF), null);
    });
    expect(callFor(LEAF)).toHaveLength(1);
    expect(hook.result.current.sections.find((s) => s.title === LEAF)!.introHeadingWarning).toBeUndefined();
  });

  test('a whole-brief run writes each introduction after its sub-sections', async () => {
    const hook = briefWithIntro();
    await act(async () => {
      await hook.result.current.startResearch();
    });
    expect(mockResearchSection.mock.calls.map(([args]) => args.heading)).toEqual([SUBS[0], SUBS[1], INTRO, LEAF]);
  });

  test('regenerating all compares each section to the new drafts written so far', async () => {
    const hook = briefWithIntro();
    await act(async () => { await hook.result.current.startResearch(); });
    mockResearchSection.mockClear();
    mockResearchSection.mockImplementation(answersInTurn([WITH_HEADINGS]));
    await act(async () => { await hook.result.current.startResearch(); });
    expect(callFor(SUBS[0])[0].outline.every((s: { content?: string }) => !s.content)).toBe(true);
    expect(callFor(SUBS[1])[0].outline[1].content).toBe(WITH_HEADINGS);
    expect(callFor(SUBS[1])[0].outline[3].content).toBeUndefined();
  });

  test('each section is researched with the whole outline, its own index and the text written so far', async () => {
    const hook = briefWithIntro();
    for (const title of [SUBS[0], SUBS[1], INTRO]) {
      await act(async () => {
        await hook.result.current.regenerate(idOf(hook, title), null);
      });
    }
    const [intro] = callFor(INTRO);
    expect(intro.currentIndex).toBe(0);
    expect(intro.outline.map((s: { title: string; level: number }) => [s.title, s.level])).toEqual([
      [INTRO, 1],
      [SUBS[0], 2],
      [SUBS[1], 2],
      [LEAF, 1],
    ]);
    // The written sub-sections send their text; the sections not yet written
    // (the introduction itself, and Costs) send none.
    expect(intro.outline[1].content).toBe(CLEAN);
    expect(intro.outline[2].content).toBe(CLEAN);
    expect(intro.outline[0].content).toBeUndefined();
    expect(intro.outline[3].content).toBeUndefined();
    expect(callFor(SUBS[1])[0].currentIndex).toBe(2);
  });

  test('AI Edit on an introduction tells the revise request its sub-headings, and accepts headings it leaves', async () => {
    mockRequestRevise.mockResolvedValue(WITH_HEADINGS);
    const hook = briefWithIntro();
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, INTRO), null);
    });
    await act(async () => {
      await hook.result.current.reviseSection(idOf(hook, INTRO), 'edit', 'Shorten it');
    });
    expect(mockRequestRevise.mock.calls.slice(-1)[0][0].introducesSubSections).toEqual(SUBS);
    await waitFor(() =>
      expect(hook.result.current.sections.find((s) => s.title === INTRO)!.introHeadingWarning).toBeUndefined(),
    );
  });

  test('the saved draft preserves headings', async () => {
    mockResearchSection.mockImplementation(answersInTurn([WITH_HEADINGS]));
    const hook = briefWithIntro();
    await act(async () => {
      await hook.result.current.regenerate(idOf(hook, INTRO), null);
    });
    await waitFor(() => {
      const saved = JSON.parse(localStorage.getItem('evidencelab_brief_history_v1') || '[]');
      expect(saved[0]?.sections?.[0]?.status).toBe('done');
      expect(saved[0]?.sections?.[0]?.introHeadingWarning).toBeUndefined();
    });
  });
});
