import React, { useState } from 'react';
import { BriefSourcesDialog } from './BriefSourcesDialog';
import { SourceSelection, toSelection, withoutField } from './briefSources';
import { BriefSourceFilterInfo, BriefSourceFilters } from './briefTypes';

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

/** New brief dialog: the filters that limit which reports every section searches.
 *  It is a full-width box like the dialog's other fields: the current filters
 *  (or "All reports") on the left, "Edit filters" on the right. */
export const BriefSourcesField: React.FC<{
  dataSource: string;
  value: BriefSourceFilters | null;
  chips: string[];
  // The filters set on the Search page, offered as a starting point.
  searchSelection?: SourceSelection | null;
  onChange: (value: BriefSourceFilters | null, chips: string[]) => void;
}> = ({ dataSource, value, chips, searchSelection, onChange }) => {
  const [dialogFrom, setDialogFrom] = useState<SourceSelection | null>(null);
  return (
    <div className="bc-field brief-sources-field">
      <span className="brief-label brief-label-spaced" id="bc-new-filters-label">
        Filters <span className="brief-label-hint">(optional — limits the reports every section searches)</span>
      </span>
      <button
        type="button"
        className="bc-select bc-filter-picker"
        aria-label="Edit filters"
        aria-describedby="bc-new-filters-label bc-new-filters-value"
        onClick={() => setDialogFrom(toSelection(value))}
      >
        <span className="bc-filter-picker-value" id="bc-new-filters-value" aria-live="polite">
          {chips.length ? <Chips chips={chips} /> : 'All reports'}
        </span>
        <span className="bc-filter-picker-action" aria-hidden="true">
          Edit filters
        </span>
      </button>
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
          onApply={(filters, nextChips) => {
            onChange(filters, filters ? nextChips : []);
            setDialogFrom(null);
          }}
          onClose={() => setDialogFrom(null)}
        />
      )}
    </div>
  );
};

/** The brief page: the brief's filters under the title, and what to fix in them. */
export const BriefSourcesLine: React.FC<{
  dataSource: string | null;
  filters: BriefSourceFilters | null;
  info: BriefSourceFilterInfo;
  canEdit: boolean;
  onChange: (value: BriefSourceFilters | null) => void;
}> = ({ dataSource, filters, info, canEdit, onChange }) => {
  const [open, setOpen] = useState(false);
  if (!dataSource) return null;
  const problemFields = new Set(info.problems.map((p) => p.field));
  const isProblem = (chip: string) => [...problemFields].some((field) => field && chip.startsWith(`${field}:`));
  const content = (
    <>
      <span className="brief-filters-bar-label">Filters</span>
      <span className="brief-filters-bar-value" id="brief-filters-value">
        {info.labels.length ? <Chips chips={info.labels} problem={isProblem} /> : 'All reports'}
      </span>
    </>
  );
  // The same box as the New brief dialog's field: the whole bar opens the
  // dialog for someone who can edit; for anyone else it only shows the filters.
  return (
    <div className="brief-sources-line">
      {canEdit ? (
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
                  onClick={() => onChange(withoutField(filters, problem.field))}
                >
                  Remove &ldquo;{problem.field}&rdquo;
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {open && (
        <BriefSourcesDialog
          dataSource={dataSource}
          initial={toSelection(filters)}
          onApply={(next) => {
            onChange(next);
            setOpen(false);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
};
