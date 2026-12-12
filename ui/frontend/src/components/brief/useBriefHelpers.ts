import type { MutableRefObject } from 'react';
import type { SectionResearchMode } from '../../utils/briefStream';
import type {
  BriefSearchSettings,
  BriefSection,
  BriefSectionRead,
  BriefSourceFilters,
} from './briefTypes';

/**
 * Small pure steps of useBrief.ts, kept apart so each can be tested on its own
 * and the hook's callbacks stay short.
 */

/** What the New-brief modal can pass to generateOutline in the same tick. */
export interface OutlineOverrides {
  topic?: string;
  instructions?: string;
  numHeadings?: number;
  sourceFilters?: BriefSourceFilters | null;
  briefSettings?: BriefSearchSettings | null;
}

/** The values generateOutline would otherwise read from state and refs. */
export interface OutlineDefaults {
  topic: string;
  instructions: string;
  numHeadings: number;
  sourceFilters: BriefSourceFilters | null;
  briefSettings: BriefSearchSettings | null;
}

/**
 * The inputs an outline is generated from: each override when given,
 * otherwise the current value. An override of null for the filters or
 * settings means "none", not "use the current one".
 */
export const outlineInputs = (overrides: OutlineOverrides | undefined, defaults: OutlineDefaults) => ({
  topic: (overrides?.topic ?? defaults.topic).trim(),
  guidance: (overrides?.instructions ?? defaults.instructions).trim(),
  numHeadings: overrides?.numHeadings ?? defaults.numHeadings,
  sourceFilters:
    (overrides?.sourceFilters !== undefined ? overrides.sourceFilters : defaults.sourceFilters) ?? undefined,
  briefSettings:
    (overrides?.briefSettings !== undefined ? overrides.briefSettings : defaults.briefSettings) ?? undefined,
});

/** How a section research run was asked for. */
export interface ResearchRunOptions {
  mode?: SectionResearchMode;
  instruction?: string | null;
}

/** The run's mode (generate unless told otherwise) and its trimmed instruction, or null. */
export const researchRunMode = (opts: ResearchRunOptions | undefined) => {
  const mode: SectionResearchMode = opts?.mode ?? 'generate';
  return {
    mode,
    isRevise: mode === 'update',
    instruction: (opts?.instruction || '').trim() || null,
  };
};

/**
 * For an update, only sources published after the section was last
 * researched (as an ISO date); null for any other run.
 */
export const publishedAfterFor = (
  mode: SectionResearchMode,
  lastResearchedAt: number | undefined,
): string | null =>
  mode === 'update' && lastResearchedAt ? new Date(lastResearchedAt).toISOString() : null;

/** What a research run focuses on: the context given, else the section's own instructions, else null. */
export const researchFocus = (context: string | null, guidance: string | undefined): string | null =>
  context?.trim() || guidance?.trim() || null;

/** A section's own author instructions, trimmed, or null when it has none. */
export const sectionGuidance = (section: Pick<BriefSection, 'guidance'> | undefined): string | null =>
  section?.guidance?.trim() || null;

/** What the Regenerate-all modal can change before a document-wide run. */
export interface ResearchOverrides {
  instructions?: string;
  voiceId?: string | null;
  targetWords?: number | null;
  sourceFilters?: BriefSourceFilters | null;
  briefSettings?: BriefSearchSettings | null;
}

/** The setters and refs applyResearchOverrides writes to. */
export interface ResearchOverrideTargets {
  setSourceFilters: (value: BriefSourceFilters | null) => void;
  setBriefSettings: (value: BriefSearchSettings | null) => void;
  setInstructions: (value: string) => void;
  setBriefVoiceId: (value: string | null) => void;
  setTargetWords: (value: number | null) => void;
  instructionsRef: MutableRefObject<string>;
  briefVoiceIdRef: MutableRefObject<string | null>;
}

/**
 * Writes each given override to state, and the instructions and voice to
 * their refs too, because the research loop reads the refs before React has
 * committed the state. Returns whether the brief's filters or settings
 * changed, in which case the brief must be saved before research starts.
 */
export const applyResearchOverrides = (
  overrides: ResearchOverrides | undefined,
  targets: ResearchOverrideTargets,
): boolean => {
  const sourcesChanged = overrides?.sourceFilters !== undefined || overrides?.briefSettings !== undefined;
  if (overrides?.sourceFilters !== undefined) targets.setSourceFilters(overrides.sourceFilters);
  if (overrides?.briefSettings !== undefined) targets.setBriefSettings(overrides.briefSettings);
  if (overrides?.instructions !== undefined) {
    targets.instructionsRef.current = overrides.instructions;
    targets.setInstructions(overrides.instructions);
  }
  if (overrides?.voiceId !== undefined) {
    targets.briefVoiceIdRef.current = overrides.voiceId;
    targets.setBriefVoiceId(overrides.voiceId);
  }
  if (overrides?.targetWords !== undefined) targets.setTargetWords(overrides.targetWords);
  return sourcesChanged;
};

/** A research failure kept in the tab's session storage, with the run it failed on. */
export type CarriedResearchFailure = NonNullable<BriefSection['researchFailure']> & {
  currentRunId: string | null;
};

/**
 * The failure to show again on a reopened section: the one stored for it, if
 * the section is still on the run that failed. A newer run clears it.
 */
export const carriedResearchFailure = (
  h: Pick<BriefSectionRead, 'id' | 'currentRunId'>,
  previousFailures: ReadonlyMap<string, CarriedResearchFailure>,
): CarriedResearchFailure | undefined =>
  previousFailures.get(h.id)?.currentRunId === (h.currentRunId ?? null)
    ? previousFailures.get(h.id)
    : undefined;

/**
 * A saved section's status and text as the API returned it: the renumbered
 * text and the sources behind its numbers. A section that isn't done shows
 * no text yet.
 */
export const shownSectionText = (
  h: Pick<BriefSectionRead, 'status' | 'renumbered'>,
): Pick<BriefSection, 'status' | 'progress' | 'content' | 'sources' | 'unresolved'> => {
  const done = h.status === 'done';
  return {
    status: done ? 'done' : 'pending',
    progress: done ? 100 : 0,
    content: done ? h.renumbered?.content || '' : '',
    sources: done ? h.renumbered?.sources || [] : [],
    unresolved: h.renumbered?.unresolved || [],
  };
};
