import type { Mock } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import axios from 'axios';
import type {
  BriefSearchSettings,
  BriefSourceFilters,
  RemoteBrief,
  SavedBrief,
} from '../components/brief/briefTypes';
import { useBrief } from '../components/brief/useBrief';

/**
 * Regenerate all sections can change the brief's filters and search settings.
 * The API researches a section with the filters and settings stored in the
 * brief, so a run that changes them saves the brief and waits for that save
 * before it researches the first section. A failed save stops the run.
 */

vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  SEARCH_SEMANTIC_HIGHLIGHTS: false,
  API_KEY: undefined,
  USER_MODULE: true,
}));
vi.mock('../components/brief/briefCitationsApi', async () =>
  (await import('./helpers/fakeBriefCitations')).fakeCitationsApi(),
);
vi.mock('axios', () => ({
  __esModule: true,
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const mockResearchSection = vi.fn();
vi.mock('../utils/briefStream', async () => ({
  __esModule: true,
  ...(await vi.importActual('../utils/briefStream')),
  researchBriefSection: (...args: unknown[]) => mockResearchSection(...args),
}));

const mockCreateBrief = vi.fn();
const mockUpdateBrief = vi.fn();
const mockListMyBriefs = vi.fn();
vi.mock('../components/brief/briefCentralApi', () => ({
  __esModule: true,
  createBrief: (...args: unknown[]) => mockCreateBrief(...args),
  updateBrief: (...args: unknown[]) => mockUpdateBrief(...args),
  listMyBriefs: (...args: unknown[]) => mockListMyBriefs(...args),
  getBrief: vi.fn(),
  deleteBriefRemote: vi.fn(),
}));

const KENYA: BriefSourceFilters = { version: 1, values: { country: ['Kenya'] }, ranges: {} };
const SETTINGS: BriefSearchSettings = {
  version: 1,
  denseWeight: 0.8,
  keywordBoostShortQueries: true,
  rerank: true,
  recencyBoost: false,
  recencyWeight: 0.15,
  recencyScaleDays: 365,
  fieldBoost: true,
  fieldBoostFields: { country: 1 },
  wideSearch: true,
  wideGroupSize: 10,
  wideLimit: 20,
  minChunkSize: 100,
  sectionTypes: ['findings'],
};
const SECTION_TEXT = 'School feeding raised enrolment in the districts it covered [1].';
const source = { chunkId: 'c1', docId: 'd1', title: 'Doc', text: 'x', score: 0.5, page: 1, index: 1 };

const serverBrief = (content: SavedBrief): RemoteBrief => ({
  id: 'srv-1',
  user_id: 'u-1',
  title: content.title,
  query: content.query,
  data_source: 'wfp',
  voice_profile_id: null,
  content,
  owner_name: null,
  can_edit: true,
  shared_with: [],
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
});

// What reached the server, in order: each save with the filters it carried,
// and each section's research.
let order: string[] = [];
const savedFilters = (content: SavedBrief): string => JSON.stringify(content.sourceFilters ?? null);

const openSavedBrief = async () => {
  const hook = renderHook(() => useBrief({ apiBaseUrl: '/api', dataSource: 'wfp', userKey: 'u-1', remote: true }));
  act(() => {
    hook.result.current.startFromTemplate('School feeding', [{ title: 'Education outcomes', sub: false }]);
  });
  await waitFor(() => expect(hook.result.current.currentBriefId).toBe('srv-1'));
  order = [];
  return hook;
};

describe('regenerate all sections with changed filters', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    (axios.post as Mock).mockResolvedValue({ data: {} });
    mockListMyBriefs.mockResolvedValue([]);
    mockCreateBrief.mockImplementation(async (args: { content: SavedBrief }) => serverBrief(args.content));
    mockUpdateBrief.mockImplementation(async (_id: string, args: { content: SavedBrief }) => {
      order.push(`save ${savedFilters(args.content)}`);
      return serverBrief(args.content);
    });
    mockResearchSection.mockImplementation(async ({ handlers }: any) => {
      order.push('research');
      handlers.onSources([source]);
      handlers.onDone({ content: SECTION_TEXT, sources: [source] });
    });
  });

  test('the new filters and settings are saved before the first section is researched', async () => {
    const hook = await openSavedBrief();

    await act(async () => {
      await hook.result.current.startResearch({ sourceFilters: KENYA, briefSettings: SETTINGS });
    });

    const research = order.indexOf('research');
    const save = order.indexOf(`save ${JSON.stringify(KENYA)}`);
    expect(research).toBeGreaterThan(-1);
    expect(save).toBeGreaterThan(-1);
    expect(save).toBeLessThan(research);
    const saved = mockUpdateBrief.mock.calls[0][1].content as SavedBrief;
    expect(saved.searchSettings).toEqual(SETTINGS);
    expect(hook.result.current.sourceFilters).toEqual(KENYA);
  });

  test('when that save fails the run does not start and the failure is shown', async () => {
    const hook = await openSavedBrief();
    mockUpdateBrief.mockRejectedValue(new Error('Unknown filter field: region'));

    await act(async () => {
      await hook.result.current.startResearch({ sourceFilters: KENYA });
    });

    expect(mockResearchSection).not.toHaveBeenCalled();
    expect(hook.result.current.error).toBe('Unknown filter field: region');
    expect(hook.result.current.researching).toBe(false);
  });

  test('a run that leaves the filters alone researches without waiting for a save', async () => {
    const hook = await openSavedBrief();

    await act(async () => {
      await hook.result.current.startResearch({ instructions: 'Lead with outcomes.' });
    });

    expect(order[0]).toBe('research');
    expect(hook.result.current.sourceFilters).toBeNull();
  });
});
