import { BRIEF_INTRO_DEFAULTS, BriefIntroConfig, resolveIntroConfig } from '../components/brief/briefIntro';

const KEY = 'application.brief.introductions';

describe('resolveIntroConfig', () => {
  test('uses the configured values', () => {
    expect(resolveIntroConfig({ target_words: 90, heading_retries: 0 })).toEqual({
      target_words: 90,
    });
  });

  test('uses the defaults when the setting is missing', () => {
    expect(BRIEF_INTRO_DEFAULTS).toEqual({ target_words: 120 });
    expect(resolveIntroConfig(undefined)).toEqual(BRIEF_INTRO_DEFAULTS);
  });

  test('fills in only the values that are missing', () => {
    expect(resolveIntroConfig({ target_words: 200 })).toEqual({ target_words: 200 });
    expect(resolveIntroConfig({ heading_retries: 3 })).toEqual({ target_words: 120 });
    expect(resolveIntroConfig({})).toEqual(BRIEF_INTRO_DEFAULTS);
  });

  test('a value that is present but invalid is an error naming it', () => {
    expect(() => resolveIntroConfig({ target_words: 0 })).toThrow(`${KEY}.target_words`);
    expect(() => resolveIntroConfig({ target_words: '120' })).toThrow(`${KEY}.target_words`);
    expect(() => resolveIntroConfig(null)).toThrow(`${KEY} must be an object`);
    expect(() => resolveIntroConfig(120)).toThrow(`${KEY} must be an object`);
  });
});

describe('BRIEF_INTRO', () => {
  const loadWith = async (brief: Record<string, unknown>): Promise<BriefIntroConfig> => {
    vi.resetModules();
    vi.doMock('../config.json', () => ({ default: { application: { brief } } }));
    const { BRIEF_INTRO } = await import('../components/brief/briefIntro');
    vi.doUnmock('../config.json');
    return BRIEF_INTRO;
  };

  test('loads with the defaults from a config.json that predates the setting', async () => {
    expect(await loadWith({ target_words: { default: null } })).toEqual({ target_words: 120 });
  });

  test('loads the configured values', async () => {
    expect(await loadWith({ introductions: { target_words: 80, heading_retries: 2 } })).toEqual({
      target_words: 80,
    });
  });
});
