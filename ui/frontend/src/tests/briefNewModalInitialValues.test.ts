import { newBriefInitialValues } from '../components/brief/BriefCentralModals';

describe('newBriefInitialValues', () => {
  test('a template brings its prompt, voice and length', () => {
    expect(newBriefInitialValues({ prompt: 'Use RCTs', voice_profile_id: 'v1', target_words: 250 }, 400)).toEqual({
      instructions: 'Use RCTs',
      voiceId: 'v1',
      targetWords: 250,
    });
  });

  test('a template without a length takes the group default', () => {
    expect(newBriefInitialValues({ prompt: null, voice_profile_id: null, target_words: null }, 400)).toEqual({
      instructions: '',
      voiceId: null,
      targetWords: 400,
    });
  });

  test('without a template there is no prompt or voice, and the group default length', () => {
    expect(newBriefInitialValues(null, 300)).toEqual({ instructions: '', voiceId: null, targetWords: 300 });
  });

  test('without a template or a group default there is no length', () => {
    expect(newBriefInitialValues(null, undefined).targetWords).toBeNull();
    expect(newBriefInitialValues(null, null).targetWords).toBeNull();
  });
});
