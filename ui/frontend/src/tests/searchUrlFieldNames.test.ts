import { getSearchStateFromURL } from '../utils/searchUrl';

const openAddress = (search: string) => {
  window.history.replaceState(null, '', `/${search}`);
  return getSearchStateFromURL(['country', 'organization'], []);
};

describe('field names read from the page address', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/');
  });

  test('a boost field named like an object property is an ordinary entry', () => {
    const { fieldBoostFields } = openAddress('?field_boost_fields=__proto__:1,country:2,language');

    expect(Object.entries(fieldBoostFields)).toEqual([
      ['__proto__', 1],
      ['country', 2],
      ['language', 0.5],
    ]);
    expect(Object.getPrototypeOf(fieldBoostFields)).toBe(Object.prototype);
  });

  test('a boost weight that is not a number becomes 0.5', () => {
    expect(openAddress('?field_boost_fields=country:high').fieldBoostFields).toEqual({
      country: 0.5,
    });
  });

  test('an address with no usable boost field gives the default fields', () => {
    expect(openAddress('?field_boost_fields=,%20,').fieldBoostFields).toEqual({
      country: 1,
      organization: 0.5,
    });
  });

  test('the two ends of a range are read together, in either order', () => {
    const { rangeFilters, filters, selectedFilters } = openAddress(
      '?src_score_max=9&src_score_min=2&tag_year_min=2020'
    );

    expect(rangeFilters).toEqual({
      src_score: { min: '2', max: '9' },
      tag_year: { min: '2020', max: '' },
    });
    expect(filters).toEqual({ src_score_max: '9', src_score_min: '2', tag_year_min: '2020' });
    expect(selectedFilters).toEqual({ country: [], organization: [] });
  });

  test('a filter given twice keeps its first value, and unknown names are ignored', () => {
    const { filters, selectedFilters } = openAddress(
      '?country=Kenya,Peru&tag_theme=health&tag_theme=food&other=1'
    );

    expect(filters).toEqual({ country: 'Kenya,Peru', tag_theme: 'health' });
    expect(selectedFilters).toEqual({
      country: ['Kenya', 'Peru'],
      organization: [],
      tag_theme: ['health'],
    });
  });
});
