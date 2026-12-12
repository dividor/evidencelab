import { getTaxonomies, orDash } from '../components/documents/DocumentsTableRow';

describe('orDash', () => {
  test.each([
    ['UNICEF', 'UNICEF'],
    [2021, 2021],
    [3.5, 3.5],
  ])('shows %j as it is', (value, expected) => {
    expect(orDash(value)).toBe(expected);
  });

  test.each([undefined, null, '', 0])('shows a dash for %j', (value) => {
    expect(orDash(value)).toBe('-');
  });
});

describe('getTaxonomies', () => {
  test('reads the taxonomies from the tag stage of the pipeline', () => {
    const taxonomies = { sdg: { name: 'SDG' } };

    expect(getTaxonomies({ pipeline: { tag: { taxonomies } } } as any)).toBe(taxonomies);
  });

  test.each([
    ['no config', undefined],
    ['no pipeline', {}],
    ['no tag stage', { pipeline: {} }],
    ['no taxonomies', { pipeline: { tag: {} } }],
  ])('has none with %s', (_label, config) => {
    expect(getTaxonomies(config as any)).toEqual({});
  });
});
