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
import { BriefSearchSettingsValues, BriefSourceFilters } from './briefTypes';
import { ContentSettingsTab, SearchSettingsTab } from './BriefSettingsTabs';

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

const LOAD_ERROR = 'Could not load the filters for this library.';

type DialogTab = 'filters' | 'search' | 'content';
const DIALOG_TABS: { id: DialogTab; label: string }[] = [
  { id: 'filters', label: 'Filters' },
  { id: 'search', label: 'Search settings' },
  { id: 'content', label: 'Content settings' },
];

/** The Filters tab: the chosen filters, and the library's filter sections. */
const FiltersTab: React.FC<{
  facets: Facets;
  selection: SourceSelection;
  chips: string[];
  onSelection: (next: SourceSelection) => void;
}> = ({ facets, selection, chips, onSelection }) => {
  const [openFields, setOpenFields] = useState<Set<string>>(
    () => new Set([...Object.keys(selection.selected), ...Object.keys(selection.ranges)]),
  );
  const [expandedLists, setExpandedLists] = useState<Set<string>>(new Set());
  const [searchTerms, setSearchTerms] = useState<Record<string, string>>({});
  const setValues = (field: string, values: string[]) =>
    onSelection({ ...selection, selected: { ...selection.selected, [field]: values } });
  const removeValue = (field: string, value: string) =>
    setValues(field, (selection.selected[field] ?? []).filter((v) => v !== value));
  const setRange = (field: string, min: string, max: string) =>
    onSelection({ ...selection, ranges: { ...selection.ranges, [field]: { min, max } } });
  return (
    <>
      {chips.length > 0 && (
        <div className="brief-sources-selected">
          <SelectedFiltersDisplay
            facets={facets}
            selectedFilters={selection.selected}
            onRemove={removeValue}
          />
          <button type="button" className="clear-filters-link" onClick={() => onSelection(EMPTY_SELECTION)}>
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
        onSearchTermChange={(field, value) => setSearchTerms((prev) => ({ ...prev, [field]: value }))}
        onToggleFilterListExpansion={(field) => setExpandedLists((prev) => toggled(prev, field))}
        onFilterValuesChange={setValues}
        onRangeChange={setRange}
      />
    </>
  );
};

/** A brief's filters and its search and content settings, on three tabs. */
export const BriefSourcesDialog: React.FC<{
  dataSource: string;
  libraryName?: string;
  initial: SourceSelection;
  initialSettings: BriefSearchSettingsValues;
  onApply: (
    filters: BriefSourceFilters | null,
    chips: string[],
    settings: BriefSearchSettingsValues,
  ) => void;
  onClose: () => void;
}> = ({ dataSource, libraryName, initial, initialSettings, onApply, onClose }) => {
  const [tab, setTab] = useState<DialogTab>('filters');
  const [selection, setSelection] = useState<SourceSelection>(initial);
  const [settings, setSettings] = useState<BriefSearchSettingsValues>(initialSettings);
  // Two answers, as on the Search page. The library's own values, with nothing
  // ticked, make the lists: the API narrows a field's values to what is
  // ticked, so a list built from the ticked answer showed only the one year
  // already chosen and no second could be added. The ticked answer gives the
  // number of matching reports.
  const [libraryFacets, setLibraryFacets] = useState<Facets | null>(null);
  const [matchFacets, setMatchFacets] = useState<Facets | null>(null);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [countError, setCountError] = useState<string | null>(null);
  const error = libraryError ?? countError;
  // Only the newest request's answer is shown.
  const requestRef = useRef(0);

  useEffect(() => {
    let current = true;
    setLibraryFacets(null);
    setLibraryError(null);
    fetchSourceFacets(dataSource, EMPTY_SELECTION)
      .then((data) => {
        if (current) setLibraryFacets(sourceFacets(data));
      })
      .catch(() => {
        if (current) setLibraryError(LOAD_ERROR);
      });
    return () => {
      current = false;
    };
  }, [dataSource]);

  useEffect(() => {
    const request = ++requestRef.current;
    setCountError(null);
    fetchSourceFacets(dataSource, selection)
      .then((data) => {
        if (request === requestRef.current) setMatchFacets(data);
      })
      .catch(() => {
        if (request === requestRef.current) setCountError(LOAD_ERROR);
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

  const facets = libraryFacets;
  const chips = useMemo(() => selectionChips(facets, selection), [facets, selection]);
  const matching = matchFacets?.matching_documents;
  const total = matchFacets?.total_documents;
  const changeSettings = (patch: Partial<BriefSearchSettingsValues>) =>
    setSettings((prev) => ({ ...prev, ...patch }));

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
              Filters and settings for this brief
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
        <div className="bc-tabs brief-settings-tabs" role="tablist" aria-label="Filters and settings">
          {DIALOG_TABS.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`brief-settings-tab-${id}`}
              aria-selected={tab === id}
              aria-controls="brief-settings-panel"
              className={`bc-tab${tab === id ? ' bc-tab-on' : ''}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div
          className="bc-modal-body brief-sources-body"
          role="tabpanel"
          id="brief-settings-panel"
          aria-labelledby={`brief-settings-tab-${tab}`}
        >
          {error && <p role="alert" className="brief-sources-error">{error}</p>}
          {!facets && !error && (
            <div className="brief-sources-loading">
              <WanderingSpinner compact label="Loading the filters for this library" />
            </div>
          )}
          {facets && tab === 'filters' && (
            <FiltersTab facets={facets} selection={selection} chips={chips} onSelection={setSelection} />
          )}
          {facets && tab === 'search' && (
            <SearchSettingsTab
              settings={settings}
              onChange={changeSettings}
              boostFields={Object.keys(facets.filter_fields)}
            />
          )}
          {facets && tab === 'content' && <ContentSettingsTab settings={settings} onChange={changeSettings} />}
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
            onClick={() => onApply(toSourceFilters(selection), chips, settings)}
            disabled={!facets}
          >
            Apply
          </button>
        </div>
      </div>
    </div>
  );
};
