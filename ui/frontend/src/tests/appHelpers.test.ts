import { buildFacetParams, contentOnceLoaded, isBackendUnreachable, resolveModelCombo } from '../appHelpers';

describe('resolveModelCombo', () => {
  const available = ['Azure', 'Vertex'];

  test('keeps the picked combination when the data source offers it', () => {
    expect(resolveModelCombo('Vertex', available, 'Azure')).toBe('Vertex');
  });

  test('falls back to the default when the pick is not offered or there is none', () => {
    expect(resolveModelCombo('Bedrock', available, 'Azure')).toBe('Azure');
    expect(resolveModelCombo(null, available, 'Azure')).toBe('Azure');
  });

  test('shows the placeholder when there is no default either', () => {
    expect(resolveModelCombo(null, [], null)).toBe('Models');
    expect(resolveModelCombo('Azure', [], undefined)).toBe('Models');
  });
});

describe('buildFacetParams', () => {
  const DATA_SOURCE_ONLY = 'data_source=uneg';

  test('sends the filters with values, then the data source', () => {
    const params = buildFacetParams({ organization: 'UNICEF', country: '', language: undefined }, 'uneg');

    expect(params.toString()).toBe(`organization=UNICEF&${DATA_SOURCE_ONLY}`);
  });

  test('adds the search text, trimmed, when given', () => {
    expect(buildFacetParams({}, 'uneg', '  school meals ').toString()).toBe(`${DATA_SOURCE_ONLY}&q=school+meals`);
  });

  test.each([undefined, '', '   '])('leaves out a missing or blank search text (%j)', (query) => {
    expect(buildFacetParams({}, 'uneg', query).toString()).toBe(DATA_SOURCE_ONLY);
  });
});

describe('isBackendUnreachable', () => {
  test.each([502, 503, 504])('is true for a %i from the proxy', (status) => {
    expect(isBackendUnreachable({ response: { status } })).toBe(true);
  });

  test.each([
    ['a 500', { response: { status: 500 } }],
    ['a 401', { response: { status: 401 } }],
    ['no response', new Error('Network Error')],
    ['nothing', undefined],
  ])('is false for %s', (_label, error) => {
    expect(isBackendUnreachable(error)).toBe(false);
  });
});

describe('contentOnceLoaded', () => {
  test('shows the placeholder while loading and the content after', () => {
    expect(contentOnceLoaded(true, 'wait', 'tab')).toBe('wait');
    expect(contentOnceLoaded(false, 'wait', 'tab')).toBe('tab');
  });
});
