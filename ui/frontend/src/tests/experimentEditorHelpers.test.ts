import { experimentDraftProblem, initialEditorState } from '../components/admin/testing/ExperimentEditor';
import type { TestExperiment } from '../types/testing';

vi.mock('../config', () => ({ __esModule: true, default: '/api' }));

const BRIEF_CASES = [{ id: 't1' }, { id: 't2' }];
const EMPTY_MATRIX = { columns: [], cases: {} };

const draft = (overrides: Partial<Parameters<typeof experimentDraftProblem>[0]> = {}) => ({
  name: 'Baseline',
  datasetId: 'd1',
  brief: false,
  cases: [],
  matrix: EMPTY_MATRIX,
  ...overrides,
});

describe('ExperimentEditor: experimentDraftProblem', () => {
  test('a named experiment on a dataset can be saved', () => {
    expect(experimentDraftProblem(draft())).toBeNull();
  });

  test('needs a name that is not only spaces', () => {
    expect(experimentDraftProblem(draft({ name: '   ' }))).toBe('Experiment name is required');
  });

  test('needs a dataset', () => {
    expect(experimentDraftProblem(draft({ datasetId: '' }))).toBe('Please select a dataset');
  });

  test('a Brief experiment needs at least one template', () => {
    const matrix = { columns: [], cases: { t1: { active: false, cols: [true], ovr: [''] } } };

    expect(experimentDraftProblem(draft({ brief: true, cases: BRIEF_CASES, matrix }))).toBe(
      'Select at least one Brief template.',
    );
  });

  test('each selected Brief template needs an expectation', () => {
    const matrix = {
      columns: [],
      cases: {
        t1: { active: true, cols: [true], ovr: [''] },
        t2: { active: true, cols: [false], ovr: [''] },
      },
    };

    expect(experimentDraftProblem(draft({ brief: true, cases: BRIEF_CASES, matrix }))).toBe(
      'Select at least one expectation for every selected Brief template.',
    );
  });

  test('a Brief experiment whose selected templates all have expectations can be saved', () => {
    const matrix = { columns: [], cases: { t1: { active: true, cols: [false, true], ovr: ['', ''] } } };

    expect(experimentDraftProblem(draft({ brief: true, cases: BRIEF_CASES, matrix }))).toBeNull();
  });
});

describe('ExperimentEditor: initialEditorState', () => {
  test('a new experiment starts empty, on the given dataset', () => {
    expect(initialEditorState(null, 'd9')).toEqual({
      name: '',
      datasetId: 'd9',
      config: { model_combo: '', group_id: '' },
      matrix: EMPTY_MATRIX,
    });
    expect(initialEditorState(undefined, undefined).datasetId).toBe('');
  });

  test('an edited experiment starts with its own name, dataset and settings', () => {
    const experiment = {
      id: 'e1',
      name: 'Baseline',
      dataset_id: 'd1',
      config: { model_combo: 'Fast', group_id: 'g1' },
      case_expectations: null,
    } as unknown as TestExperiment;

    const state = initialEditorState(experiment, 'd9');

    expect(state.name).toBe('Baseline');
    expect(state.datasetId).toBe('d1');
    expect(state.config).toEqual({ model_combo: 'Fast', group_id: 'g1' });
  });
});
