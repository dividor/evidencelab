import { WanderingSpinner } from '../../WanderingSpinner';
import React, { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import API_BASE_URL from '../../../config';
import type {
  Assertion,
  AssertionMatrix as MatrixValue,
  CaseRowState,
  TestCase,
  TestDataset,
  TestExperiment,
} from '../../../types/testing';
import type { EvaluationTemplate } from './BriefEvaluationTemplates';
import { evaluationTemplatesUrl } from './BriefEvaluationTemplates';
import AssertionMatrix from './AssertionMatrix';

interface ExperimentEditorProps {
  // When editing an existing draft, the experiment is provided.
  experiment?: TestExperiment | null;
  // Pre-selected dataset when creating from a dataset context (optional).
  initialDatasetId?: string | null;
  onBack: () => void;
  // Called with the (possibly new) experiment id once it has been saved.
  onSaved: (experimentId: string) => void;
}

/* ------------------------------------------------------------------ */
/*  Config form                                                       */
/* ------------------------------------------------------------------ */

export interface ConfigDraft {
  model_combo: string;
  group_id: string;
}

const stringField = (v: unknown): string => (typeof v === 'string' ? v : '');

export const configToDraft = (
  config?: Record<string, unknown> | null,
): ConfigDraft => ({
  model_combo: stringField((config || {}).model_combo),
  group_id: stringField((config || {}).group_id),
});

export const draftToConfig = (draft: ConfigDraft): Record<string, unknown> => {
  const config: Record<string, unknown> = {};
  if (draft.model_combo.trim()) config.model_combo = draft.model_combo.trim();
  if (draft.group_id.trim()) config.group_id = draft.group_id.trim();
  return config;
};

export interface GroupOption {
  id: string;
  name: string;
}

interface ConfigFormProps {
  draft: ConfigDraft;
  modelCombos: string[];
  groups: GroupOption[];
  onChange: (draft: ConfigDraft) => void;
  // Show the per-field helper captions (hidden in the compact create modal).
  showHints?: boolean;
}

export const ConfigForm: React.FC<ConfigFormProps> = ({
  draft,
  modelCombos,
  groups,
  onChange,
  showHints = true,
}) => {
  const set = (patch: Partial<ConfigDraft>) => onChange({ ...draft, ...patch });
  return (
    <div className="testing-config-grid">
      <div className="form-group">
        <label htmlFor="cfg-combo">Model combo</label>
        <select
          id="cfg-combo"
          value={draft.model_combo}
          onChange={(e) => set({ model_combo: e.target.value })}
        >
          {modelCombos.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        {showHints && (
          <p className="text-muted" style={{ marginTop: '0.25rem' }}>
            Embedding, summary and reranker models (same combos as the search UI).
          </p>
        )}
      </div>
      <div className="form-group">
        <label htmlFor="cfg-group">Run as group</label>
        <select
          id="cfg-group"
          value={draft.group_id}
          onChange={(e) => set({ group_id: e.target.value })}
        >
          <option value="">Select a group...</option>
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
            </option>
          ))}
        </select>
        {showHints && (
          <p className="text-muted" style={{ marginTop: '0.25rem' }}>
            Search settings + summary prompt from this group (rerank, sections, …).
          </p>
        )}
      </div>
    </div>
  );
};

/* ------------------------------------------------------------------ */
/*  Per-case assertion section                                        */
/* ------------------------------------------------------------------ */

// Coerce a stored case_expectations blob into a valid matrix. Legacy drafts
// used the old per-case shape ({caseId: [assertions]}) which has no
// columns/cases keys; those are dropped (incompatible) and start empty.
const toMatrix = (raw: unknown): MatrixValue => {
  if (
    raw &&
    typeof raw === 'object' &&
    Array.isArray((raw as MatrixValue).columns) &&
    typeof (raw as MatrixValue).cases === 'object' &&
    (raw as MatrixValue).cases !== null
  ) {
    const m = raw as MatrixValue;
    return { columns: m.columns, cases: m.cases };
  }
  return { columns: [], cases: {} };
};

// Ensure every displayed case has an explicit state before saving: cases the
// user never touched default to active (so they run) with all columns padded.
// Unlisted cases are treated as inactive by the runner, so this materialises
// the editor's visible defaults into the persisted matrix.
const normalizeMatrix = (matrix: MatrixValue, caseList: Pick<TestCase, 'id'>[], defaultActive = true): MatrixValue => {
  const ncols = matrix.columns.length;
  const cases: Record<string, CaseRowState> = {};
  caseList.forEach((c) => {
    const prev = matrix.cases[c.id];
    cases[c.id] = {
      active: prev ? prev.active : defaultActive,
      cols: Array.from({ length: ncols }, (_, i) => Boolean(prev?.cols?.[i])),
      ovr: Array.from({ length: ncols }, (_, i) => prev?.ovr?.[i] ?? ''),
    };
  });
  return { columns: matrix.columns, cases };
};

/**
 * What the editor's fields start with: the experiment's own values when
 * editing one, or else an empty form on the given dataset.
 */
export const initialEditorState = (
  experiment?: TestExperiment | null,
  initialDatasetId?: string | null,
): { name: string; datasetId: string; config: ConfigDraft; matrix: MatrixValue } => ({
  name: experiment?.name || '',
  datasetId: experiment?.dataset_id || initialDatasetId || '',
  config: configToDraft(experiment?.config),
  matrix: toMatrix(experiment?.case_expectations),
});

/**
 * Why the experiment can't be saved yet, as the message to show, or null when
 * it can: it needs a name and a dataset, and a Brief experiment needs at least
 * one template, each with at least one expectation.
 */
export const experimentDraftProblem = ({
  name,
  datasetId,
  brief,
  cases,
  matrix,
}: {
  name: string;
  datasetId: string;
  brief: boolean;
  cases: Array<Pick<TestCase, 'id'>>;
  matrix: MatrixValue;
}): string | null => {
  if (!name.trim()) return 'Experiment name is required';
  if (!datasetId) return 'Please select a dataset';
  if (!brief) return null;
  if (!cases.some(c => matrix.cases[c.id]?.active)) return 'Select at least one Brief template.';
  if (cases.some(c => matrix.cases[c.id]?.active && !matrix.cases[c.id]?.cols.some(Boolean))) {
    return 'Select at least one expectation for every selected Brief template.';
  }
  return null;
};

/* ------------------------------------------------------------------ */
/*  Main editor                                                       */
/* ------------------------------------------------------------------ */

const ExperimentEditor: React.FC<ExperimentEditorProps> = ({
  experiment,
  initialDatasetId,
  onBack,
  onSaved,
}) => {
  const isEdit = Boolean(experiment);

  const [datasets, setDatasets] = useState<TestDataset[]>([]);
  const [initial] = useState(() => initialEditorState(experiment, initialDatasetId));
  const [name, setName] = useState(initial.name);
  const [datasetId, setDatasetId] = useState<string>(initial.datasetId);
  const [config, setConfig] = useState<ConfigDraft>(initial.config);
  const [matrix, setMatrix] = useState<MatrixValue>(initial.matrix);

  const [cases, setCases] = useState<Pick<TestCase, 'id' | 'input'>[]>([]);
  const [modelCombos, setModelCombos] = useState<string[]>([]);
  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [casesLoading, setCasesLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const selectedDataset = datasets.find((d) => d.id === datasetId) || null;

  // Load the model combos for the config form, filtered by the dataset's data
  // source — mirroring the app's top model-combo menu. New experiments default
  // to the first (system default) combo so the run uses that combo's fast,
  // API-based reranker rather than the heavy local default reranker.
  const comboDataSource = selectedDataset?.data_source;
  useEffect(() => {
    if (!comboDataSource) return undefined;
    let cancelled = false;
    const params = `?data_source=${encodeURIComponent(comboDataSource)}`;
    axios
      .get<Record<string, unknown>>(`${API_BASE_URL}/config/model-combos${params}`)
      .then((resp) => {
        if (cancelled) return;
        const names = Object.keys(resp.data || {});
        setModelCombos(names);
        if (!isEdit) {
          setConfig((c) =>
            c.model_combo && names.includes(c.model_combo)
              ? c
              : { ...c, model_combo: names[0] || '' },
          );
        }
      })
      .catch(() => {
        // Non-fatal: the combo dropdown is empty if config can't be loaded.
      });
    return () => {
      cancelled = true;
    };
  }, [comboDataSource, isEdit]);

  // Load user groups for the "Run as group" dropdown.
  useEffect(() => {
    let cancelled = false;
    axios
      .get<GroupOption[]>(`${API_BASE_URL}/groups/`)
      .then((resp) => {
        if (!cancelled) setGroups(resp.data || []);
      })
      .catch(() => {
        // Non-fatal: groups may be unavailable (user module off) — dropdown empty.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Load datasets for the dropdown.
  const fetchDatasets = useCallback(async () => {
    try {
      const resp = await axios.get<TestDataset[]>(`${API_BASE_URL}/testing/datasets`);
      setDatasets(resp.data);
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to load datasets');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDatasets();
  }, [fetchDatasets]);

  // Load the cases for the currently-selected dataset.
  const capability = selectedDataset?.capability;
  useEffect(() => {
    let active = true;
    setCases([]);
    if (!datasetId || !capability) return;
    setCasesLoading(true);
    const request = capability === 'brief'
      ? Promise.all([
        axios.get<EvaluationTemplate[]>(evaluationTemplatesUrl),
        axios.get<Assertion[]>(`${API_BASE_URL}/testing/brief-expectations`),
      ]).then(([templates, defaults]) => {
        const rows = templates.data.map(t => ({ id: t.id, input: { query: t.name, sections: t.sections, heading_numbers: t.heading_numbers } }));
        if (active) setMatrix(previous => {
          const columns = previous.columns.length ? previous.columns : defaults.data;
          const cases = Object.fromEntries(rows.map(row => {
            const saved = previous.cases[row.id];
            const checks = saved && previous.columns.length ? saved.cols : columns.map(() => true);
            return [row.id, { ...saved, active: saved?.active ?? false, cols: checks }];
          }));
          return { columns, cases };
        });
        return rows;
      })
      : axios.get<TestCase[]>(`${API_BASE_URL}/testing/datasets/${datasetId}/cases`).then(({ data }) => data);
    request.then(rows => { if (active) setCases(rows); })
      .catch(() => { if (active) setError('Could not load experiment inputs.'); })
      .finally(() => { if (active) setCasesLoading(false); });
    return () => { active = false; };
  }, [datasetId, capability]);

  const handleDatasetChange = (id: string) => {
    if (id !== datasetId) {
      // Switching dataset invalidates the assertion matrix (different cases).
      setMatrix({ columns: [], cases: {} });
    }
    setDatasetId(id);
  };

  const brief = capability === 'brief';
  const buildBody = () => ({
    dataset_id: datasetId,
    name: name.trim(),
    config: draftToConfig(config),
    case_expectations: normalizeMatrix(matrix, cases, !brief),
  });

  // Save the draft (POST for new, PUT for existing). Returns the experiment id.
  const save = async (): Promise<string | null> => {
    const problem = experimentDraftProblem({ name, datasetId, brief, cases, matrix });
    if (problem) {
      setError(problem);
      return null;
    }
    setSaving(true);
    setError('');
    try {
      if (isEdit && experiment) {
        const { name: editedName, config: editedConfig, case_expectations } = buildBody();
        await axios.put(`${API_BASE_URL}/testing/experiments/${experiment.id}`, {
          name: editedName, config: editedConfig, case_expectations,
        });
        return experiment.id;
      }
      const resp = await axios.post<TestExperiment>(
        `${API_BASE_URL}/testing/experiments`,
        buildBody(),
      );
      return resp.data.id;
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to save experiment');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleSave = async () => {
    const id = await save();
    if (id) onSaved(id);
  };

  if (loading) return <WanderingSpinner label="Loading experiment" />;

  return (
    <div className="admin-section testing-section">
      {error && (
        <div className="auth-error">
          {error}
          <button className="auth-error-dismiss" onClick={() => setError('')}>&times;</button>
        </div>
      )}

      <div className="testing-editor-header">
        <button className="btn-sm" onClick={onBack}>&larr; Back to experiments</button>
        <div className="testing-editor-title">
          <h3 style={{ margin: 0 }}>{isEdit ? 'Edit experiment' : 'New experiment'}</h3>
        </div>
      </div>

      <div className="form-group">
        <label htmlFor="exp-name">Experiment name</label>
        <input
          id="exp-name"
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Baseline run"
        />
      </div>

      <div className="form-group">
        <label htmlFor="exp-dataset">Dataset</label>
        <select
          id="exp-dataset"
          value={datasetId}
          onChange={(e) => handleDatasetChange(e.target.value)}
          disabled={isEdit}
        >
          <option value="">Select a dataset...</option>
          {datasets.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name} ({d.capability} · {d.data_source})
            </option>
          ))}
        </select>
      </div>

      <div className="admin-section" style={{ marginTop: 0 }}>
        <h4>Run configuration</h4>
        <ConfigForm
          draft={config}
          modelCombos={modelCombos}
          groups={groups}
          onChange={setConfig}
        />
      </div>

      <div className="admin-section" style={{ marginTop: 0 }}>
        <h4>{brief ? 'Templates and expectations' : 'Expectations per test case'}</h4>
        <p className="text-muted" style={{ marginTop: 0 }}>
          {brief ? 'Select the Brief templates to evaluate. Each template supplies its subject, section headings and research instructions. The standard checks are selected for every template. Use + Expectation to add your own.'
            : 'Choose the cases and expectations to run. Use a column checkbox to apply an expectation to all cases.'}
        </p>
        {!selectedDataset && (
          <p className="text-muted">Select a dataset to define expectations for its cases.</p>
        )}
        {selectedDataset && casesLoading && (
          <WanderingSpinner label="Loading cases" compact />
        )}
        {selectedDataset && !casesLoading && (
          <AssertionMatrix
            capability={selectedDataset.capability}
            cases={cases}
            value={matrix}
            onChange={setMatrix}
          />
        )}
      </div>

      <div className="testing-case-editor-actions">
        <button className="btn-sm btn-cancel" onClick={onBack} disabled={saving}>
          Cancel
        </button>
        <button className="btn-sm btn-primary" onClick={handleSave} disabled={saving}>
          {saving ? 'Saving...' : 'Save'}
        </button>
      </div>
      <p className="text-muted" style={{ marginTop: '0.5rem' }}>
        Run this experiment from the Experiments table once saved.
      </p>
    </div>
  );
};

export default ExperimentEditor;
