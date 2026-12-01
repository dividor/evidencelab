import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Facets } from '../../types/api';
import { FilterSections, SelectedFiltersDisplay } from '../filters/FilterComponents';
import { WanderingSpinner } from '../WanderingSpinner';
import {
  EMPTY_SELECTION,
  SourceSelection,
  fetchSourceFacets,
  sourceFacets,
  toSourceFilters,
} from './briefSources';
import { BriefSourceFilters } from './briefTypes';

/** Short labels for what is ticked, as the chips on Search show them. */
export const selectionChips = (facets: Facets | null, selection: SourceSelection): string[] => {
  const label = (field: string) => facets?.filter_fields[field] ?? field;
  return [
    ...Object.entries(selection.selected)
      .filter(([, values]) => values.length)
      .map(([field, values]) => `${label(field)}: ${values.join(', ')}`),
    ...Object.entries(selection.ranges)
      .filter(([, r]) => r.min.trim() || r.max.trim())
      .map(([field, r]) => `${label(field)}: ${r.min.trim() || '…'}–${r.max.trim() || '…'}`),
  ];
};

const toggled = (set: Set<string>, key: string): Set<string> => {
  const next = new Set(set);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  return next;
};

export const BriefSourcesDialog: React.FC<{
  dataSource: string;
  libraryName?: string;
  initial: SourceSelection;
  onApply: (filters: BriefSourceFilters | null, chips: string[]) => void;
  onClose: () => void;
}> = ({ dataSource, libraryName, initial, onApply, onClose }) => {
  const [selection, setSelection] = useState<SourceSelection>(initial);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openFields, setOpenFields] = useState<Set<string>>(
    () => new Set([...Object.keys(initial.selected), ...Object.keys(initial.ranges)]),
  );
  const [expandedLists, setExpandedLists] = useState<Set<string>>(new Set());
  const [searchTerms, setSearchTerms] = useState<Record<string, string>>({});
  // Only the newest request's answer is shown.
  const requestRef = useRef(0);

  useEffect(() => {
    const request = ++requestRef.current;
    setError(null);
    fetchSourceFacets(dataSource, selection)
      .then((data) => {
        if (request === requestRef.current) setFacets(sourceFacets(data));
      })
      .catch(() => {
        if (request === requestRef.current) setError('Could not load the filters for this library.');
      });
  }, [dataSource, selection]);

  // Escape closes this dialog only; the New brief dialog under it stays open.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const chips = useMemo(() => selectionChips(facets, selection), [facets, selection]);
  const matching = facets?.matching_documents;
  const total = facets?.total_documents;

  const setValues = (field: string, values: string[]) =>
    setSelection((prev) => ({ ...prev, selected: { ...prev.selected, [field]: values } }));
  const removeValue = (field: string, value: string) =>
    setValues(field, (selection.selected[field] ?? []).filter((v) => v !== value));
  const setRange = (field: string, min: string, max: string) =>
    setSelection((prev) => ({ ...prev, ranges: { ...prev.ranges, [field]: { min, max } } }));

  return (
    <div className="brief-modal-overlay brief-sources-overlay" onClick={onClose}>
      <div
        className="brief-modal bc-modal brief-sources-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="brief-sources-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="brief-modal-head">
          <div>
            <div className="brief-modal-title" id="brief-sources-title">
              Filters for this brief
            </div>
            <div className="brief-modal-sub">
              {libraryName ? `${libraryName}. ` : ''}Every section searches only the reports that
              match. The section prompts still decide what is relevant.
            </div>
          </div>
          <button className="brief-modal-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>
        <div className="bc-modal-body brief-sources-body">
          {error && <p role="alert" className="brief-sources-error">{error}</p>}
          {!facets && !error && (
            <div className="brief-sources-loading">
              <WanderingSpinner compact label="Loading the filters for this library" />
            </div>
          )}
          {facets && (
            <>
              {chips.length > 0 && (
                <div className="brief-sources-selected">
                  <SelectedFiltersDisplay
                    facets={facets}
                    selectedFilters={selection.selected}
                    onRemove={removeValue}
                  />
                  <button
                    type="button"
                    className="clear-filters-link"
                    onClick={() => setSelection(EMPTY_SELECTION)}
                  >
                    Clear all
                  </button>
                </div>
              )}
              <FilterSections
                facets={facets}
                selectedFilters={selection.selected}
                rangeFilters={selection.ranges}
                collapsedFilters={openFields}
                expandedFilterLists={expandedLists}
                filterSearchTerms={searchTerms}
                titleSearchResults={[]}
                facetSearchResults={{}}
                onToggleFilter={(field) => setOpenFields((prev) => toggled(prev, field))}
                onSearchTermChange={(field, value) =>
                  setSearchTerms((prev) => ({ ...prev, [field]: value }))
                }
                onToggleFilterListExpansion={(field) =>
                  setExpandedLists((prev) => toggled(prev, field))
                }
                onFilterValuesChange={setValues}
                onRangeChange={setRange}
              />
            </>
          )}
        </div>
        <div className="bc-modal-actions brief-sources-actions">
          <span className="brief-sources-count" aria-live="polite">
            {matching != null && total != null
              ? `${matching.toLocaleString()} of ${total.toLocaleString()} reports match`
              : ''}
          </span>
          <button className="brief-btn brief-btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            className="brief-btn brief-btn-primary"
            onClick={() => onApply(toSourceFilters(selection), chips)}
            disabled={!facets}
          >
            Apply filters
          </button>
        </div>
      </div>
    </div>
  );
};
