import React, { useEffect, useState } from 'react';
import { BriefSourcesDialog } from './BriefSourcesDialog';
import {
  SourceSelection,
  describeSearchSettings,
  toSavedSettings,
  toSelection,
  withoutField,
} from './briefSources';
import { BriefSearchSettingsValues, BriefSourceFilterInfo, BriefSourceFilters } from './briefTypes';

const hasSelection = (selection: SourceSelection | null | undefined): boolean =>
  !!selection &&
  (Object.values(selection.selected).some((values) => values.length > 0) ||
    Object.values(selection.ranges).some((r) => r.min.trim() || r.max.trim()));

const Chips: React.FC<{ chips: string[]; problem?: (chip: string) => boolean }> = ({ chips, problem }) => (
  <>
    {chips.map((chip) => (
      <span key={chip} className={`brief-sources-chip${problem?.(chip) ? ' brief-sources-chip-problem' : ''}`}>
        {chip}
      </span>
    ))}
  </>
);

/** Settings that differ from the group defaults: a plainer tag than a filter's,
 *  so what is searched and how it is searched read apart. */
const SettingChips: React.FC<{ labels: string[] }> = ({ labels }) => (
  <>
    {labels.map((label) => (
      <span key={label} className="brief-sources-chip brief-settings-chip">
        {label}
      </span>
    ))}
  </>
);

/** The filters, or "All reports", then the changed settings. */
const FiltersSummary: React.FC<{
  filters: string[];
  settings: string[];
  problem?: (chip: string) => boolean;
}> = ({ filters, settings, problem }) => (
  <>
    {filters.length ? <Chips chips={filters} problem={problem} /> : <span>All reports</span>}
    <SettingChips labels={settings} />
  </>
);

/** The settings of a brief not saved yet that differ from the group defaults,
 *  as the API words them. */
const useSettingLabels = (dataSource: string, settings: BriefSearchSettingsValues) => {
  const [labels, setLabels] = useState<string[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    setFailed(false);
    describeSearchSettings(dataSource, settings)
      .then((next) => {
        if (current) setLabels(next);
      })
      .catch(() => {
        if (current) setFailed(true);
      });
    return () => {
      current = false;
    };
  }, [dataSource, settings]);
  return { labels, failed };
};

/** The filters and settings every section's research uses, as a field in a
 *  dialog (New brief, Regenerate all sections). It is a full-width box like
 *  the dialog's other fields: the current filters (or "All reports") and
 *  changed settings on the left, "Edit filters" on the right. */
export const BriefSourcesField: React.FC<{
  dataSource: string;
  value: BriefSourceFilters | null;
  chips: string[];
  settings: BriefSearchSettingsValues;
  // The filters set on the Search page, offered as a starting point.
  searchSelection?: SourceSelection | null;
  // Start of the field's element ids, so two dialogs' fields never share one.
  idPrefix?: string;
  onChange: (
    value: BriefSourceFilters | null,
    chips: string[],
    settings: BriefSearchSettingsValues,
  ) => void;
}> = ({ dataSource, value, chips, settings, searchSelection, idPrefix = 'bc-new-filters', onChange }) => {
  const [dialogFrom, setDialogFrom] = useState<SourceSelection | null>(null);
  const described = useSettingLabels(dataSource, settings);
  const labelId = `${idPrefix}-label`;
  const valueId = `${idPrefix}-value`;
  return (
    <div className="bc-field brief-sources-field">
      <span className="brief-label brief-label-spaced" id={labelId}>
        Filters <span className="brief-label-hint">(optional — limits the reports every section searches)</span>
      </span>
      <button
        type="button"
        className="bc-select bc-filter-picker"
        aria-label="Edit filters"
        aria-describedby={`${labelId} ${valueId}`}
        onClick={() => setDialogFrom(toSelection(value))}
      >
        <span className="bc-filter-picker-value" id={valueId} aria-live="polite">
          <FiltersSummary filters={chips} settings={described.labels} />
        </span>
        <span className="bc-filter-picker-action" aria-hidden="true">
          Edit filters
        </span>
      </button>
      {described.failed && (
        <p className="brief-sources-error" role="alert">
          Could not check the search settings. They are saved with the brief as shown in the dialog.
        </p>
      )}
      {hasSelection(searchSelection) && (
        <button
          type="button"
          className="clear-filters-link brief-sources-from-search"
          onClick={() => setDialogFrom(searchSelection ?? null)}
        >
          Use my current Search filters
        </button>
      )}
      {dialogFrom && (
        <BriefSourcesDialog
          dataSource={dataSource}
          initial={dialogFrom}
          initialSettings={settings}
          onApply={(filters, nextChips, nextSettings) => {
            onChange(filters, filters ? nextChips : [], nextSettings);
            setDialogFrom(null);
          }}
          onClose={() => setDialogFrom(null)}
        />
      )}
    </div>
  );
};

/** A dialog's own copy of a brief's filters and settings: what its field
 *  shows, and what is saved if the dialog is confirmed. Closing the dialog
 *  leaves the brief as it was. `changed` is true once the filters dialog has
 *  been applied. */
export const useBriefFiltersDraft = (initial: {
  filters: BriefSourceFilters | null;
  chips: string[];
  settings: BriefSearchSettingsValues | null;
}) => {
  const [filters, setFilters] = useState<BriefSourceFilters | null>(initial.filters);
  const [chips, setChips] = useState<string[]>(initial.chips);
  const [settings, setSettings] = useState<BriefSearchSettingsValues | null>(initial.settings);
  const [changed, setChanged] = useState(false);
  return {
    filters,
    chips,
    settings,
    changed,
    // Null for a brief kept in this browser only, which has no settings.
    savedSettings: settings ? toSavedSettings(settings) : null,
    change: (next: BriefSourceFilters | null, nextChips: string[], nextSettings: BriefSearchSettingsValues) => {
      setFilters(next);
      setChips(nextChips);
      setSettings(nextSettings);
      setChanged(true);
    },
  };
};

/** The New brief dialog's filters and settings: what its field shows, and
 *  what the new brief saves. Settings start from the Search page's. */
export const useNewBriefFilters = (searchPageSettings: BriefSearchSettingsValues | null | undefined) =>
  useBriefFiltersDraft({ filters: null, chips: [], settings: searchPageSettings ?? null });

/** The field in a dialog (New brief, Regenerate all sections), when the brief
 *  can have filters. */
export const NewBriefFiltersField: React.FC<{
  dataSource: string | null | undefined;
  searchSelection?: SourceSelection | null;
  idPrefix?: string;
  state: ReturnType<typeof useBriefFiltersDraft>;
}> = ({ dataSource, searchSelection, idPrefix, state }) =>
  dataSource && state.settings ? (
    <BriefSourcesField
      dataSource={dataSource}
      value={state.filters}
      chips={state.chips}
      settings={state.settings}
      searchSelection={searchSelection}
      idPrefix={idPrefix}
      onChange={state.change}
    />
  ) : null;

/** The brief page: the brief's filters and changed settings under the title,
 *  and what to fix in them. */
export const BriefSourcesLine: React.FC<{
  dataSource: string | null;
  filters: BriefSourceFilters | null;
  info: BriefSourceFilterInfo;
  canEdit: boolean;
  onFiltersChange: (value: BriefSourceFilters | null) => void;
  onSettingsChange: (value: BriefSearchSettingsValues) => void;
}> = ({ dataSource, filters, info, canEdit, onFiltersChange, onSettingsChange }) => {
  const [open, setOpen] = useState(false);
  if (!dataSource) return null;
  const problemFields = new Set(info.problems.map((p) => p.field));
  const isProblem = (chip: string) => [...problemFields].some((field) => field && chip.startsWith(`${field}:`));
  const content = (
    <>
      <span className="brief-filters-bar-label">Filters</span>
      <span className="brief-filters-bar-value" id="brief-filters-value">
        <FiltersSummary filters={info.labels} settings={info.settingLabels} problem={isProblem} />
      </span>
    </>
  );
  // The settings come from the API's read; until it has answered there is
  // nothing to edit them from.
  const editable = canEdit && info.searchSettings !== null;
  // The same box as the New brief dialog's field: the whole bar opens the
  // dialog for someone who can edit; for anyone else it only shows the filters.
  return (
    <div className="brief-sources-line">
      {editable ? (
        <button
          type="button"
          className="brief-filters-bar brief-filters-bar-button"
          aria-label="Edit filters"
          aria-describedby="brief-filters-value"
          onClick={() => setOpen(true)}
        >
          {content}
          <span className="bc-filter-picker-action" aria-hidden="true">
            Edit filters
          </span>
        </button>
      ) : (
        <div className="brief-filters-bar">{content}</div>
      )}
      {info.problems.length > 0 && (
        <div className="brief-sources-problem" role="alert">
          {info.problems.map((problem) => (
            <div key={problem.field || problem.message} className="brief-sources-problem-row">
              <span>{problem.message} Research can&apos;t run until it&apos;s fixed.</span>
              {canEdit && problem.field && (
                <button
                  type="button"
                  className="brief-btn brief-btn-secondary brief-btn-sm"
                  onClick={() => onFiltersChange(withoutField(filters, problem.field))}
                >
                  Remove &ldquo;{problem.field}&rdquo;
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {open && info.searchSettings && (
        <BriefSourcesDialog
          dataSource={dataSource}
          initial={toSelection(filters)}
          initialSettings={info.searchSettings}
          onApply={(next, _chips, settings) => {
            onFiltersChange(next);
            onSettingsChange(settings);
            setOpen(false);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
};
