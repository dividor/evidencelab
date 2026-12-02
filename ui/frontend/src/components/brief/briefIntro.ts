import configJson from '../../config.json';

/** Default length for a parent section with no section or document word target. */
export interface BriefIntroConfig {
  target_words: number;
}

export const BRIEF_INTRO_DEFAULTS: BriefIntroConfig = { target_words: 120 };

const INTRO_KEY = 'application.brief.introductions';

const checkedSetting = (
  value: unknown,
  name: keyof BriefIntroConfig,
  min: number,
  fallback: number,
): number => {
  if (value === undefined) return fallback;
  if (typeof value !== 'number' || !Number.isInteger(value) || value < min) {
    throw new Error(`config.json ${INTRO_KEY}.${name} must be a whole number of at least ${min}`);
  }
  return value;
};

/** The introduction settings from config.json, with the defaults for any
 *  that are not set. */
export const resolveIntroConfig = (raw: unknown): BriefIntroConfig => {
  if (raw === undefined) return { ...BRIEF_INTRO_DEFAULTS };
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error(`config.json ${INTRO_KEY} must be an object`);
  }
  const settings = raw as Record<string, unknown>;
  return {
    target_words: checkedSetting(settings.target_words, 'target_words', 1, BRIEF_INTRO_DEFAULTS.target_words),
  };
};

export const BRIEF_INTRO: BriefIntroConfig = resolveIntroConfig(
  (configJson as { application: { brief?: { introductions?: unknown } } }).application.brief
    ?.introductions,
);

export interface OutlineEntry {
  id: string;
  title: string;
  level: number; // 1 = section, 2 = sub-section
  guidance?: string | null;
}

/** Titles of the sub-sections under a top-level section; [] when it has none
 *  (or is itself a sub-section). */
export const subSectionTitles = (sections: OutlineEntry[], id: string): string[] => {
  const idx = sections.findIndex((s) => s.id === id);
  if (idx < 0 || sections[idx].level === 2) return [];
  const subs: string[] = [];
  for (let i = idx + 1; i < sections.length && sections[i].level === 2; i++) {
    // A heading cleared of its title has nothing to introduce.
    if (sections[i].title.trim()) subs.push(sections[i].title);
  }
  return subs;
};

/** A parent with its own assignment writes to that assignment. */
export const introChildTitles = (sections: OutlineEntry[], id: string, focus?: string | null): string[] => {
  const section = sections.find((entry) => entry.id === id);
  return focus?.trim() || section?.guidance?.trim() ? [] : subSectionTitles(sections, id);
};

/** Section targets override document targets. Untargeted introductions use the configured length. */
export const sectionTargetWords = (
  sectionTarget: number | null | undefined,
  subSections: string[],
  briefTarget: number | null,
  introTarget: number = BRIEF_INTRO.target_words,
): number | null => {
  if (sectionTarget != null) return sectionTarget;
  return briefTarget ?? (subSections.length ? introTarget : null);
};

/**
 * The order a whole-brief run researches sections in: each top-level section
 * that has sub-sections comes after them, so its introduction can see what
 * they say; everything else keeps reading order.
 */
export const researchOrder = (sections: OutlineEntry[]): string[] => {
  const order: string[] = [];
  for (let i = 0; i < sections.length; i++) {
    const s = sections[i];
    if (s.level === 2) {
      // A sub-section before any top-level heading has no introduction to wait for.
      if (!sections.slice(0, i).some((p) => p.level !== 2)) order.push(s.id);
      continue;
    }
    let j = i + 1;
    while (j < sections.length && sections[j].level === 2) {
      order.push(sections[j].id);
      j++;
    }
    order.push(s.id);
  }
  return order;
};
