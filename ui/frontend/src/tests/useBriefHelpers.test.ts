import {
  applyResearchOverrides,
  carriedResearchFailure,
  CarriedResearchFailure,
  outlineInputs,
  publishedAfterFor,
  researchFocus,
  researchRunMode,
  sectionGuidance,
  shownSectionText,
} from '../components/brief/useBriefHelpers';
import type { BriefSearchSettings, BriefSectionRead, BriefSourceFilters } from '../components/brief/briefTypes';

const FILTERS = { organization: ['WFP'] } as unknown as BriefSourceFilters;
const OTHER_FILTERS = { country: ['Kenya'] } as unknown as BriefSourceFilters;
const SETTINGS = { rerank: true } as unknown as BriefSearchSettings;

const DEFAULTS = {
  topic: '  School meals  ',
  instructions: ' Focus on Kenya ',
  numHeadings: 6,
  sourceFilters: FILTERS,
  briefSettings: SETTINGS,
};

describe('outlineInputs', () => {
  test('without overrides it uses the current values, trimmed', () => {
    expect(outlineInputs(undefined, DEFAULTS)).toEqual({
      topic: 'School meals',
      guidance: 'Focus on Kenya',
      numHeadings: 6,
      sourceFilters: FILTERS,
      briefSettings: SETTINGS,
    });
  });

  test('overrides win over the current values', () => {
    const inputs = outlineInputs(
      { topic: ' Cash ', instructions: '', numHeadings: 3, sourceFilters: OTHER_FILTERS },
      DEFAULTS,
    );

    expect(inputs).toEqual({
      topic: 'Cash',
      guidance: '',
      numHeadings: 3,
      sourceFilters: OTHER_FILTERS,
      briefSettings: SETTINGS,
    });
  });

  test('an override of null means no filters or settings, sent as undefined', () => {
    const inputs = outlineInputs({ sourceFilters: null, briefSettings: null }, DEFAULTS);

    expect(inputs.sourceFilters).toBeUndefined();
    expect(inputs.briefSettings).toBeUndefined();
  });

  test('current values of null are sent as undefined too', () => {
    const inputs = outlineInputs(undefined, { ...DEFAULTS, sourceFilters: null, briefSettings: null });

    expect(inputs.sourceFilters).toBeUndefined();
    expect(inputs.briefSettings).toBeUndefined();
  });
});

describe('researchRunMode', () => {
  test('a run with no options generates, with no instruction', () => {
    expect(researchRunMode(undefined)).toEqual({ mode: 'generate', isRevise: false, instruction: null });
  });

  test('an update is a revise and keeps its trimmed instruction', () => {
    expect(researchRunMode({ mode: 'update', instruction: '  add 2024 data ' })).toEqual({
      mode: 'update',
      isRevise: true,
      instruction: 'add 2024 data',
    });
  });

  test.each([null, '', '   '])('an instruction of %j is none', (instruction) => {
    expect(researchRunMode({ instruction }).instruction).toBeNull();
  });
});

describe('publishedAfterFor', () => {
  const LAST_RUN = Date.UTC(2026, 0, 2, 3, 4, 5);

  test('an update asks for sources published since the last run', () => {
    expect(publishedAfterFor('update', LAST_RUN)).toBe('2026-01-02T03:04:05.000Z');
  });

  test('an update of a section never researched has no date', () => {
    expect(publishedAfterFor('update', undefined)).toBeNull();
  });

  test('other runs have no date', () => {
    expect(publishedAfterFor('generate', LAST_RUN)).toBeNull();
  });
});

describe('researchFocus', () => {
  test('the context given comes first', () => {
    expect(researchFocus(' Kenya only ', 'Use RCTs')).toBe('Kenya only');
  });

  test('without context it is the section guidance', () => {
    expect(researchFocus(null, ' Use RCTs ')).toBe('Use RCTs');
    expect(researchFocus('   ', 'Use RCTs')).toBe('Use RCTs');
  });

  test('with neither it is null', () => {
    expect(researchFocus(null, undefined)).toBeNull();
    expect(researchFocus('', ' ')).toBeNull();
  });
});

describe('sectionGuidance', () => {
  test('is the trimmed guidance', () => {
    expect(sectionGuidance({ guidance: ' Use RCTs ' })).toBe('Use RCTs');
  });

  test('is null for a missing section or empty guidance', () => {
    expect(sectionGuidance(undefined)).toBeNull();
    expect(sectionGuidance({})).toBeNull();
    expect(sectionGuidance({ guidance: '  ' })).toBeNull();
  });
});

describe('applyResearchOverrides', () => {
  const makeTargets = () => ({
    setSourceFilters: vi.fn(),
    setBriefSettings: vi.fn(),
    setInstructions: vi.fn(),
    setBriefVoiceId: vi.fn(),
    setTargetWords: vi.fn(),
    instructionsRef: { current: 'old instructions' },
    briefVoiceIdRef: { current: 'old-voice' as string | null },
  });

  test('without overrides nothing is written and the sources are unchanged', () => {
    const targets = makeTargets();

    expect(applyResearchOverrides(undefined, targets)).toBe(false);
    expect(applyResearchOverrides({}, targets)).toBe(false);
    for (const setter of [targets.setSourceFilters, targets.setBriefSettings, targets.setInstructions,
      targets.setBriefVoiceId, targets.setTargetWords]) {
      expect(setter).not.toHaveBeenCalled();
    }
    expect(targets.instructionsRef.current).toBe('old instructions');
    expect(targets.briefVoiceIdRef.current).toBe('old-voice');
  });

  test('instructions, voice and length go to state, and instructions and voice to their refs', () => {
    const targets = makeTargets();

    const changed = applyResearchOverrides({ instructions: 'new', voiceId: null, targetWords: 300 }, targets);

    expect(changed).toBe(false);
    expect(targets.setInstructions).toHaveBeenCalledWith('new');
    expect(targets.instructionsRef.current).toBe('new');
    expect(targets.setBriefVoiceId).toHaveBeenCalledWith(null);
    expect(targets.briefVoiceIdRef.current).toBeNull();
    expect(targets.setTargetWords).toHaveBeenCalledWith(300);
  });

  test.each([
    [{ sourceFilters: OTHER_FILTERS }, 'setSourceFilters', OTHER_FILTERS],
    [{ sourceFilters: null }, 'setSourceFilters', null],
    [{ briefSettings: SETTINGS }, 'setBriefSettings', SETTINGS],
  ] as const)('%j changes the sources', (overrides, setter, value) => {
    const targets = makeTargets();

    expect(applyResearchOverrides(overrides, targets)).toBe(true);
    expect(targets[setter]).toHaveBeenCalledWith(value);
  });
});

describe('carriedResearchFailure', () => {
  const failure: CarriedResearchFailure = { mode: 'generate', message: 'Timed out', currentRunId: 'run-1' };
  const failures = new Map([['s1', failure]]);

  test('a section still on the failed run shows the failure again', () => {
    expect(carriedResearchFailure({ id: 's1', currentRunId: 'run-1' }, failures)).toBe(failure);
  });

  test('a newer run clears it', () => {
    expect(carriedResearchFailure({ id: 's1', currentRunId: 'run-2' }, failures)).toBeUndefined();
  });

  test('a section with no run matches a failure stored with no run', () => {
    const noRun = new Map([['s1', { ...failure, currentRunId: null }]]);

    expect(carriedResearchFailure({ id: 's1', currentRunId: null }, noRun)).toEqual({ ...failure, currentRunId: null });
  });

  test('a section with no stored failure has none', () => {
    expect(carriedResearchFailure({ id: 's2', currentRunId: null }, failures)).toBeUndefined();
  });
});

describe('shownSectionText', () => {
  const renumbered = {
    content: 'Attendance rose [1].',
    sources: [{ docId: 'd1' }],
    unresolved: [{ marker: 2 }],
    grouping: 'passage',
    computedAt: 1,
  } as unknown as BriefSectionRead['renumbered'];

  test('a done section shows the renumbered text and sources', () => {
    expect(shownSectionText({ status: 'done', renumbered })).toEqual({
      status: 'done',
      progress: 100,
      content: 'Attendance rose [1].',
      sources: [{ docId: 'd1' }],
      unresolved: [{ marker: 2 }],
    });
  });

  test('any other section is pending with no text, keeping its unresolved markers', () => {
    expect(shownSectionText({ status: 'researching', renumbered })).toEqual({
      status: 'pending',
      progress: 0,
      content: '',
      sources: [],
      unresolved: [{ marker: 2 }],
    });
  });

  test('a section without renumbered text shows none', () => {
    const bare = { status: 'done', renumbered: undefined } as unknown as Pick<BriefSectionRead, 'status' | 'renumbered'>;

    expect(shownSectionText(bare)).toEqual({ status: 'done', progress: 100, content: '', sources: [], unresolved: [] });
  });
});
