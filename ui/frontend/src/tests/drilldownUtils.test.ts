import { DrilldownNode } from '../types/api';
import {
  buildContextualSearchQuery,
  getAncestorLabels,
  serializeDrilldownTree,
  serializeFullDrilldownTree,
  patchNodeInTree,
} from '../utils/drilldownUtils';

const CASH_TRANSFERS_IN_NIGER = 'cash transfers in Niger';
const IMPROVED_FOOD_SECURITY = 'improved food security';
const GENDER_OUTCOMES = 'gender outcomes';
const CASH_TRANSFERS = 'cash transfers';
const ROOT_SUMMARY_ABOUT_CLIMATE = 'Root summary about climate';

describe('getAncestorLabels', () => {
  const tree: DrilldownNode = {
    id: 'root',
    label: CASH_TRANSFERS_IN_NIGER,
    children: [
      {
        id: 'a',
        label: IMPROVED_FOOD_SECURITY,
        children: [
          { id: 'a1', label: GENDER_OUTCOMES, children: [] },
          { id: 'a2', label: 'follow-up', children: [] },
        ],
      },
      { id: 'b', label: 'unrelated branch', children: [] },
    ],
  };

  test('returns just the root label when target is the root', () => {
    expect(getAncestorLabels(tree, 'root')).toEqual([CASH_TRANSFERS_IN_NIGER]);
  });

  test('returns root + leaf for a top-level child', () => {
    expect(getAncestorLabels(tree, 'a'))
      .toEqual([CASH_TRANSFERS_IN_NIGER, IMPROVED_FOOD_SECURITY]);
  });

  test('returns full path for a deeply-nested target', () => {
    expect(getAncestorLabels(tree, 'a1'))
      .toEqual([
        CASH_TRANSFERS_IN_NIGER,
        IMPROVED_FOOD_SECURITY,
        GENDER_OUTCOMES,
      ]);
  });

  test('returns [] when the target is not in the tree', () => {
    expect(getAncestorLabels(tree, 'missing')).toEqual([]);
  });

  test('returns [] when tree is null/undefined', () => {
    expect(getAncestorLabels(null, 'a1')).toEqual([]);
    expect(getAncestorLabels(undefined, 'a1')).toEqual([]);
  });

  test('returns [] when targetId is null/undefined/empty', () => {
    expect(getAncestorLabels(tree, null)).toEqual([]);
    expect(getAncestorLabels(tree, undefined)).toEqual([]);
    expect(getAncestorLabels(tree, '')).toEqual([]);
  });
});

describe('buildContextualSearchQuery', () => {
  test('returns leaf only when there is no root context', () => {
    expect(buildContextualSearchQuery(CASH_TRANSFERS, '', null))
      .toBe(CASH_TRANSFERS);
  });

  test('appends root context to leaf at the top level', () => {
    // No parent label yet — user is one level into the drilldown.
    expect(buildContextualSearchQuery(IMPROVED_FOOD_SECURITY, CASH_TRANSFERS_IN_NIGER, null))
      .toBe('improved food security cash transfers in Niger');
  });

  test('inserts parent label between leaf and root for deeper drilldowns', () => {
    expect(
      buildContextualSearchQuery(
        GENDER_OUTCOMES,
        CASH_TRANSFERS_IN_NIGER,
        IMPROVED_FOOD_SECURITY,
      ),
    ).toBe('gender outcomes improved food security cash transfers in Niger');
  });

  test('omits parent label when it equals the root (avoid duplication)', () => {
    expect(
      buildContextualSearchQuery(
        'follow-up',
        CASH_TRANSFERS_IN_NIGER,
        CASH_TRANSFERS_IN_NIGER,
      ),
    ).toBe('follow-up cash transfers in Niger');
  });

  test('omits parent label when it equals the leaf', () => {
    expect(
      buildContextualSearchQuery(
        'food security',
        CASH_TRANSFERS_IN_NIGER,
        'food security',
      ),
    ).toBe('food security cash transfers in Niger');
  });

  test('returns leaf only when leaf equals root', () => {
    expect(buildContextualSearchQuery(CASH_TRANSFERS, CASH_TRANSFERS, null))
      .toBe(CASH_TRANSFERS);
  });

  test('trims whitespace on inputs', () => {
    expect(buildContextualSearchQuery('  leaf  ', '  root  ', '  parent  '))
      .toBe('leaf parent root');
  });

  test('treats undefined parent label as no parent', () => {
    expect(buildContextualSearchQuery('leaf', 'root', undefined))
      .toBe('leaf root');
  });
});

const makeSampleTree = (): DrilldownNode => ({
  id: 'root',
  label: 'Climate adaptation',
  summary: ROOT_SUMMARY_ABOUT_CLIMATE,
  prompt: 'Summarize climate adaptation',
  results: [{
    chunk_id: 'r1', doc_id: 'd1', text: 'result text', title: 'Doc 1', score: 0.9,
    headings: ['H1'], page_num: 1, organization: 'UN', year: '2024',
    metadata: { heavy_field: 'x'.repeat(1000) },
  } as any],
  translatedText: null,
  translatedLang: null,
  expanded: false,
  children: [
    {
      id: 'dd-1',
      label: 'Resilience',
      summary: 'Child summary about resilience',
      prompt: 'Summarize resilience',
      results: [],
      translatedText: 'Resumen traducido',
      translatedLang: 'es',
      expanded: true,
      children: [
        {
          id: 'dd-2',
          label: 'Urban resilience',
          summary: 'Grandchild summary',
          prompt: 'Summarize urban resilience',
          results: [],
          translatedText: null,
          translatedLang: null,
          expanded: false,
          children: [],
        },
      ],
    },
    {
      id: 'dd-3',
      label: 'Food security',
      summary: 'Food security summary',
      prompt: 'Summarize food security',
      results: [],
      translatedText: null,
      translatedLang: null,
      expanded: false,
      children: [],
    },
  ],
});

describe('serializeDrilldownTree (lightweight)', () => {
  test('preserves only id, label, and children structure', () => {
    const tree = makeSampleTree();
    const serialized = serializeDrilldownTree(tree);

    expect(serialized.id).toBe('root');
    expect(serialized.label).toBe('Climate adaptation');
    expect(serialized.children).toHaveLength(2);
    expect(serialized).not.toHaveProperty('summary');
    expect(serialized).not.toHaveProperty('prompt');
    expect(serialized).not.toHaveProperty('results');
  });

  test('recurses into children', () => {
    const tree = makeSampleTree();
    const serialized = serializeDrilldownTree(tree);

    expect(serialized.children[0].id).toBe('dd-1');
    expect(serialized.children[0].label).toBe('Resilience');
    expect(serialized.children[0]).not.toHaveProperty('summary');
    expect(serialized.children[0].children).toHaveLength(1);
    expect(serialized.children[0].children[0].id).toBe('dd-2');
  });
});

describe('serializeFullDrilldownTree', () => {
  test('preserves summary, translations, and slim results but strips prompt', () => {
    const tree = makeSampleTree();
    const serialized = serializeFullDrilldownTree(tree);

    expect(serialized.id).toBe('root');
    expect(serialized.summary).toBe(ROOT_SUMMARY_ABOUT_CLIMATE);
    // Prompt is stripped to empty string to save space
    expect(serialized.prompt).toBe('');
    expect(serialized.results).toHaveLength(1);
    expect(serialized.expanded).toBe(false);
    expect(serialized.translatedText).toBeNull();
    expect(serialized.translatedLang).toBeNull();
  });

  test('strips heavy metadata from results, keeps display fields', () => {
    const tree = makeSampleTree();
    const serialized = serializeFullDrilldownTree(tree);
    const result = serialized.results[0];

    // Display fields preserved
    expect(result.chunk_id).toBe('r1');
    expect(result.doc_id).toBe('d1');
    expect(result.text).toBe('result text');
    expect(result.title).toBe('Doc 1');
    expect(result.score).toBe(0.9);
    expect(result.headings).toEqual(['H1']);
    expect(result.organization).toBe('UN');
    expect(result.year).toBe('2024');
    // Heavy metadata is stripped
    expect(result.metadata).toBeUndefined();
    expect(result.chunk_elements).toBeUndefined();
    expect(result.tables).toBeUndefined();
    expect(result.images).toBeUndefined();
  });

  test('preserves translation data on children', () => {
    const tree = makeSampleTree();
    const serialized = serializeFullDrilldownTree(tree);
    const child = serialized.children[0];

    expect(child.translatedText).toBe('Resumen traducido');
    expect(child.translatedLang).toBe('es');
    expect(child.expanded).toBe(true);
  });

  test('recurses fully into nested children', () => {
    const tree = makeSampleTree();
    const serialized = serializeFullDrilldownTree(tree);
    const grandchild = serialized.children[0].children[0];

    expect(grandchild.id).toBe('dd-2');
    expect(grandchild.summary).toBe('Grandchild summary');
    expect(grandchild.children).toHaveLength(0);
  });
});

describe('patchNodeInTree', () => {
  test('patches root node summary and results', () => {
    const tree = makeSampleTree();
    const newResults = [{ chunk_id: 'new1' } as any];
    const patched = patchNodeInTree(tree, 'root', 'Updated root summary', newResults);

    expect(patched.summary).toBe('Updated root summary');
    expect(patched.results).toEqual(newResults);
    // Original tree is not mutated
    expect(tree.summary).toBe(ROOT_SUMMARY_ABOUT_CLIMATE);
  });

  test('patches a child node', () => {
    const tree = makeSampleTree();
    const patched = patchNodeInTree(tree, 'dd-1', 'Updated child', []);

    expect(patched.children[0].summary).toBe('Updated child');
    // Root is unchanged
    expect(patched.summary).toBe(ROOT_SUMMARY_ABOUT_CLIMATE);
    // Sibling is unchanged
    expect(patched.children[1].summary).toBe('Food security summary');
  });

  test('patches a deeply nested node', () => {
    const tree = makeSampleTree();
    const patched = patchNodeInTree(tree, 'dd-2', 'Updated grandchild', []);
    const grandchild = patched.children[0].children[0];

    expect(grandchild.summary).toBe('Updated grandchild');
    expect(grandchild.results).toEqual([]);
  });

  test('returns unchanged tree when target ID not found', () => {
    const tree = makeSampleTree();
    const patched = patchNodeInTree(tree, 'nonexistent', 'No effect', []);

    expect(patched.summary).toBe(ROOT_SUMMARY_ABOUT_CLIMATE);
    expect(patched.children[0].summary).toBe('Child summary about resilience');
  });
});
