import React, { useCallback, useMemo, useState, useEffect, useRef } from 'react';
import { Facets, FacetValue, SearchResult, DrilldownNode, SummaryModelConfig } from '../../types/api';
import API_BASE_URL from '../../config';
import { AiSummaryPanel } from '../AiSummaryPanel';
import { FiltersPanel } from '../filters/FiltersPanel';
import { MobileFiltersToggle } from '../MobileFiltersToggle';
import { SearchResultsList } from '../SearchResultsList';
import { ResultsHeaderRow } from '../ResultsHeaderRow';
import { useCarouselScroll } from '../../hooks/useCarouselScroll';
import type { GroupSortBy } from '../../utils/resultGrouping';
import type { ExpansionCommand } from '../SearchResultsList';
import { useRatings } from '../../hooks/useRatings';
import type { Rating } from '../../hooks/useRatings';
import { useAuth } from '../../hooks/useAuth';
import RatingModal from '../ratings/RatingModal';
import { serializeDrilldownTree } from '../../utils/drilldownUtils';
import { buildResultsCoverageText } from '../../utils/resultsCoverage';
import { useDevFixtureSearch } from '../../__fixtures__/useDevFixtureSearch';
import { canRate } from '../../utils/ratingAccess';
import { joinFilterValues, splitFilterValues } from '../../utils/filterValues';
import { WanderingSpinner } from '../WanderingSpinner';

interface SearchTabContentProps {
  filtersExpanded: boolean;
  activeFiltersCount: number;
  onToggleFiltersExpanded: () => void;
  onClearFilters: () => void;
  facets: Facets | null;
  selectedFilters: Record<string, string[]>;
  rangeFilters: Record<string, { min: string; max: string }>;
  collapsedFilters: Set<string>;
  expandedFilterLists: Set<string>;
  filterSearchTerms: Record<string, string>;
  titleSearchResults: FacetValue[];
  facetSearchResults: Record<string, FacetValue[]>;
  onRemoveFilter: (coreField: string, value: string) => void;
  onToggleFilter: (coreField: string) => void;
  onFilterSearchTermChange: (coreField: string, value: string) => void;
  onToggleFilterListExpansion: (coreField: string) => void;
  onFilterValuesChange: (coreField: string, nextValues: string[]) => void;
  onRangeChange: (coreField: string, min: string, max: string) => void;
  searchDenseWeight: number;
  onSearchDenseWeightChange: (value: number) => void;
  keywordBoostShortQueries: boolean;
  onKeywordBoostChange: (value: boolean) => void;
  semanticHighlighting: boolean;
  onSemanticHighlightingChange: (value: boolean) => void;
  minScore: number;
  maxScore: number;
  onMinScoreChange: (value: number) => void;
  autoMinScore: boolean;
  onAutoMinScoreToggle: (value: boolean) => void;
  rerankEnabled: boolean;
  onRerankToggle: (value: boolean) => void;
  recencyBoostEnabled: boolean;
  onRecencyBoostToggle: (value: boolean) => void;
  recencyWeight: number;
  onRecencyWeightChange: (value: number) => void;
  recencyScaleDays: number;
  onRecencyScaleDaysChange: (value: number) => void;
  minChunkSize: number;
  onMinChunkSizeChange: (value: number) => void;
  sectionTypes: string[];
  onSectionTypesChange: (next: string[]) => void;
  deduplicateEnabled: boolean;
  onDeduplicateToggle: (value: boolean) => void;
  wideSearch: boolean;
  onWideSearchToggle: (value: boolean) => void;
  wideGroupSize: number;
  onWideGroupSizeChange: (value: number) => void;
  wideLimit: number;
  onWideLimitChange: (value: number) => void;
  groupByDocument: boolean;
  onGroupByDocumentToggle: (value: boolean) => void;
  summaryLimitResults: boolean;
  onSummaryLimitResultsChange: (value: boolean) => void;
  summaryMaxResults: number;
  onSummaryMaxResultsChange: (value: number) => void;
  summaryTemperature: number;
  onSummaryTemperatureChange: (value: number) => void;
  fieldBoostEnabled: boolean;
  onFieldBoostToggle: (value: boolean) => void;
  fieldBoostFields: Record<string, number>;
  onFieldBoostFieldsChange: (fields: Record<string, number>) => void;
  aiSummaryEnabled: boolean;
  aiSummaryCollapsed: boolean;
  aiSummaryExpanded: boolean;
  aiSummaryLoading: boolean;
  aiSummary: string;
  aiPrompt: string;
  showPromptModal: boolean;
  selectedDomain: string;
  results: SearchResult[];
  loading: boolean;
  query: string;
  selectedDoc: SearchResult | null;
  onResultClick: (result: SearchResult) => void;
  onOpenPrompt: () => void;
  onClosePrompt: () => void;
  onToggleCollapsed: () => void;
  onToggleExpanded: () => void;
  onOpenMetadata: (result: SearchResult) => void;
  onLanguageChange: (result: SearchResult, newLang: string) => void;
  onRequestHighlight?: (chunkId: string, text: string) => void;
  onRegenerateAiSummary?: (results: SearchResult[]) => void;
  aiSummaryResults: SearchResult[];
  aiSummaryTranslatedText?: string | null;
  aiSummaryTranslatingLang?: string | null;
  aiSummaryTranslatedLang?: string | null;
  aiSummaryTranslationError?: string | null;
  onAiSummaryLanguageChange?: (newLang: string) => void;
  searchId: string;
  aiDrilldownStackDepth?: number;
  aiDrilldownHighlight?: string;
  onAiDrilldown?: (selectedText: string) => void;
  onAiDrilldownBack?: () => void;
  aiDrilldownTree?: DrilldownNode | null;
  aiDrilldownCurrentNodeId?: string | null;
  onAiDrilldownNavigate?: (nodeId: string) => void;
  onFindOutMore?: (keyFacts: string[]) => void;
  findOutMoreLoading?: boolean;
  findOutMoreActiveFact?: string | null;
  requestShowGraph?: boolean;
  dataSource?: string;
  summaryModelConfig?: SummaryModelConfig | null;
  hasSearchRun?: boolean;
  onSaveResearch?: (title: string) => void;
  saveResearchLoading?: boolean;
  saveResearchStatus?: 'idle' | 'saved' | 'error';
  onLoadPreviousResearch?: () => void;
  onGlobalSummaryGenerated?: (summary: string, results: SearchResult[]) => void;
  onAddNodeToTree?: (parentId: string, query: string) => void;
  onRemoveNodeFromTree?: (nodeId: string) => void;
  addingNodeParentId?: string | null;
  onAddNodeClick?: (parentId: string) => void;
  onAddNodeCancel?: () => void;
}

/** Extracted sub-component for the org buttons, document thumbnail carousel, and filter indicator */
const SearchResultFilters: React.FC<{
  uniqueOrgs: Array<{ org: string; count: number }>;
  coverageText: string;
  filteredOrgs: string[];
  onOrgToggle: (org: string) => void;
  filteredDocIds: string[];
  onDocToggle: (docId: string) => void;
  filteredUniqueDocuments: SearchResult[];
  documentResultCounts: Map<string, number>;
  selectedDomain: string;
  hasActiveFilter: boolean;
  filterLabel: string | null;
  thumbnailsRef: React.RefObject<HTMLDivElement | null>;
  canScrollLeft: boolean;
  canScrollRight: boolean;
  scrollThumbnails: (direction: 'left' | 'right') => void;
  onClearAll: () => void;
  /** Group-by-document mode: rows carry the thumbnails, so the strip is not shown. */
  hideDocumentStrip: boolean;
}> = ({
  uniqueOrgs,
  coverageText,
  filteredOrgs,
  onOrgToggle,
  filteredDocIds,
  onDocToggle,
  filteredUniqueDocuments,
  documentResultCounts,
  selectedDomain,
  hasActiveFilter,
  filterLabel,
  thumbnailsRef,
  canScrollLeft,
  canScrollRight,
  scrollThumbnails,
  onClearAll,
  hideDocumentStrip,
}) => (
  <div className="search-result-filters">
    <span className="search-result-filters-hint">
      {hideDocumentStrip ? 'Click on organizations to refine results' : 'Click on documents or organizations to refine results'}
    </span>
    {uniqueOrgs.length > 0 && (
      <div className="search-result-filters-orgs">
        {uniqueOrgs.map(({ org, count }) => (
          <button
            key={org}
            className={`search-result-filters-org-label ${filteredOrgs.includes(org) ? 'active' : ''}`}
            onClick={() => onOrgToggle(org)}
          >
            {org} ({count})
          </button>
        ))}
        <span className="result-info">
          <button
            type="button"
            className="result-info-icon"
            aria-label="What do these result counts mean?"
            aria-describedby="results-coverage-tip"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12" y2="12" /><line x1="12" y1="8" x2="12.01" y2="8" /></svg>
          </button>
          <span className="result-info-tooltip" role="tooltip" id="results-coverage-tip">
            {coverageText}
          </span>
        </span>
      </div>
    )}
    {!hideDocumentStrip && (
    <div className="search-result-filters-thumbnails">
      {canScrollLeft && (
        <button
          className="thumbnail-carousel-arrow thumbnail-carousel-arrow-left"
          onClick={() => scrollThumbnails('left')}
          aria-label="Scroll left"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="15 18 9 12 15 6" /></svg>
        </button>
      )}
      <div className="search-result-filters-thumbnails-container" ref={thumbnailsRef}>
        {filteredUniqueDocuments.map((doc) => {
          const dataSource = doc.data_source || selectedDomain;
          const thumbnailUrl = doc.doc_id
            ? `${API_BASE_URL}/document/${doc.doc_id}/thumbnail?data_source=${dataSource}`
            : null;
          const isSelected = filteredDocIds.includes(doc.doc_id);
          const resultCount = documentResultCounts.get(doc.doc_id) || 0;
          return (
            <div
              key={doc.doc_id}
              className={`search-result-filters-thumbnail ${isSelected ? 'selected' : ''}`}
              onClick={() => onDocToggle(doc.doc_id)}
              title={doc.title || 'Untitled'}
            >
              {resultCount > 0 && (
                <span
                  className="search-result-filters-thumbnail-count"
                  title={`${resultCount} result${resultCount === 1 ? '' : 's'} from this document`}
                >
                  {resultCount}
                </span>
              )}
              <div className="search-result-filters-thumbnail-image">
                {thumbnailUrl ? (
                  <img
                    src={thumbnailUrl}
                    alt={doc.title || 'Document thumbnail'}
                    className="search-result-filters-thumbnail-img"
                    onError={(e) => {
                      (e.target as HTMLImageElement).style.display = 'none';
                    }}
                  />
                ) : (
                  <div className="search-result-filters-thumbnail-placeholder">
                    No thumbnail
                  </div>
                )}
              </div>
              <div className="search-result-filters-thumbnail-info">
                <div className="search-result-filters-thumbnail-title">
                  {doc.title || 'Untitled'}
                </div>
                {(doc.organization || doc.year) && (
                  <div className="search-result-filters-thumbnail-source">
                    {doc.organization}
                    {doc.organization && doc.year && ' \u2022 '}
                    {doc.year}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
      {canScrollRight && (
        <button
          className="thumbnail-carousel-arrow thumbnail-carousel-arrow-right"
          onClick={() => scrollThumbnails('right')}
          aria-label="Scroll right"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 18 15 12 9 6" /></svg>
        </button>
      )}
    </div>
    )}
    {hasActiveFilter && (
      <div className="search-result-filters-indicator">
        <span className="search-result-filters-indicator-text">
          Showing results from: <strong>{filterLabel}</strong>
        </span>
        <button
          className="search-result-filters-clear"
          onClick={onClearAll}
        >
          × Clear filters
        </button>
      </div>
    )}
  </div>
);

/** Whether AI summary panel should be visible (has content or is loading) */
const isAiSummaryVisible = (
  configEnabled: boolean, results: SearchResult[],
  loading: boolean, summary: string,
): boolean => {
  if (!configEnabled) return false;
  return results.length > 0 || loading || Boolean(summary);
};

/** Resolve the AI-rating scope for a drilldown node id.
 *
 * The Map key for cached ratings uses ``''`` for the root summary (back-compat
 * with ratings created before drilldown scoping), while the submit payload
 * needs ``undefined`` for the root so it serialises to ``null`` server-side.
 * Both shapes are derived here so the component body avoids the conditionals
 * (keeps its cyclomatic complexity below the repo threshold). */
const resolveAiRatingScope = (
  drilldownNodeId: string | null | undefined,
): { key: string; itemId: string | undefined } => ({
  key: drilldownNodeId || '',
  itemId: drilldownNodeId || undefined,
});

/** The rating dialog for the AI summary, while it is open. */
export const AiSummaryRatingModal: React.FC<{
  isOpen: boolean;
  initialScore: number;
  rating?: Rating;
  onClose: () => void;
  onSubmit: (score: number, comment: string) => void;
  onDelete: (ratingId: string) => void;
}> = ({ isOpen, initialScore, rating, onClose, onSubmit, onDelete }) => {
  if (!isOpen) return null;
  return (
    <RatingModal
      isOpen={isOpen}
      onClose={onClose}
      title="Rate this AI summary"
      initialScore={initialScore}
      initialComment={rating?.comment || ''}
      onSubmit={onSubmit}
      onDelete={rating?.id ? () => onDelete(rating.id) : undefined}
    />
  );
};

export const SearchTabContent: React.FC<SearchTabContentProps> = ({
  filtersExpanded,
  activeFiltersCount,
  onToggleFiltersExpanded,
  onClearFilters,
  facets,
  selectedFilters,
  rangeFilters,
  collapsedFilters,
  expandedFilterLists,
  filterSearchTerms,
  titleSearchResults,
  facetSearchResults,
  onRemoveFilter,
  onToggleFilter,
  onFilterSearchTermChange,
  onToggleFilterListExpansion,
  onFilterValuesChange,
  onRangeChange,
  searchDenseWeight,
  onSearchDenseWeightChange,
  keywordBoostShortQueries,
  onKeywordBoostChange,
  semanticHighlighting,
  onSemanticHighlightingChange,
  minScore,
  maxScore,
  onMinScoreChange,
  autoMinScore,
  onAutoMinScoreToggle,
  rerankEnabled,
  onRerankToggle,
  recencyBoostEnabled,
  onRecencyBoostToggle,
  recencyWeight,
  onRecencyWeightChange,
  recencyScaleDays,
  onRecencyScaleDaysChange,
  minChunkSize,
  onMinChunkSizeChange,
  sectionTypes,
  onSectionTypesChange,
  deduplicateEnabled,
  onDeduplicateToggle,
  wideSearch,
  onWideSearchToggle,
  wideGroupSize,
  onWideGroupSizeChange,
  wideLimit,
  onWideLimitChange,
  groupByDocument,
  onGroupByDocumentToggle,
  summaryLimitResults,
  onSummaryLimitResultsChange,
  summaryMaxResults,
  onSummaryMaxResultsChange,
  summaryTemperature,
  onSummaryTemperatureChange,
  fieldBoostEnabled,
  onFieldBoostToggle,
  fieldBoostFields,
  onFieldBoostFieldsChange,
  aiSummaryEnabled,
  aiSummaryCollapsed,
  aiSummaryExpanded,
  aiSummaryLoading,
  aiSummary,
  aiPrompt,
  showPromptModal,
  selectedDomain,
  results,
  loading,
  query,
  selectedDoc,
  onResultClick,
  onOpenPrompt,
  onClosePrompt,
  onToggleCollapsed,
  onToggleExpanded,
  onOpenMetadata,
  onLanguageChange,
  onRequestHighlight,
  onRegenerateAiSummary,
  aiSummaryResults,
  aiSummaryTranslatedText,
  aiSummaryTranslatingLang,
  aiSummaryTranslatedLang,
  aiSummaryTranslationError,
  onAiSummaryLanguageChange,
  searchId,
  aiDrilldownStackDepth,
  aiDrilldownHighlight,
  onAiDrilldown,
  onAiDrilldownBack,
  aiDrilldownTree,
  aiDrilldownCurrentNodeId,
  onAiDrilldownNavigate,
  onFindOutMore,
  findOutMoreLoading,
  findOutMoreActiveFact,
  requestShowGraph,
  dataSource,
  summaryModelConfig,
  hasSearchRun,
  onSaveResearch,
  saveResearchLoading,
  saveResearchStatus,
  onLoadPreviousResearch,
  onGlobalSummaryGenerated,
  onAddNodeToTree,
  onRemoveNodeFromTree,
  addingNodeParentId,
  onAddNodeClick,
  onAddNodeCancel,
}) => {
  // Dev-only: when REACT_APP_DEV_FIXTURES=true AND the user typed a query
  // AND no real results came back, substitute a realistic fixture so the
  // Search Results list, AI summary panel, and Export-to-Word button can
  // all be exercised without a running backend. In every other case this
  // is a no-op — isFixtureActive is false and the originals flow through.
  const { effectiveResults, effectiveAiSummary, isFixtureActive } =
    useDevFixtureSearch({ query, results, aiSummary, loading });

  const [filteredOrgs, setFilteredOrgs] = useState<string[]>(() => {
    const params = new URLSearchParams(window.location.search);
    return splitFilterValues(params.get('carousel_org'));
  });
  const [filteredDocIds, setFilteredDocIds] = useState<string[]>(() => {
    const params = new URLSearchParams(window.location.search);
    return splitFilterValues(params.get('carousel_doc'));
  });
  const isUserFilterAction = useRef(false);
  const prevSearchIdRef = useRef(searchId);
  const pendingUrlFilterRegen = useRef(filteredOrgs.length > 0 || filteredDocIds.length > 0);

  // Auth state for ratings
  const { isAuthenticated } = useAuth();
  const ratingsAllowed = canRate(isAuthenticated);

  // Ratings for search results (keyed by chunk_id)
  const {
    ratings: searchResultRatings,
    submitRating,
    deleteRating,
  } = useRatings({
    ratingType: 'search_result',
    referenceId: searchId,
    enabled: ratingsAllowed && results.length > 0,
  });

  // AI summary rating (keyed by '' since no item_id)
  const {
    ratings: aiSummaryRatings,
    submitRating: submitAiRating,
    deleteRating: deleteAiRating,
  } = useRatings({
    ratingType: 'ai_summary',
    referenceId: searchId,
    enabled: ratingsAllowed && !!aiSummary,
  });

  const [aiRatingModalOpen, setAiRatingModalOpen] = useState(false);
  const [aiRatingModalInitialScore, setAiRatingModalInitialScore] = useState(0);
  // Scope ratings to the currently-viewed summary node so each drilldown summary
  // is rated independently. Root summary keeps item_id=null/'' for back-compat
  // with ratings created before drilldown scoping existed.
  const aiRatingScope = resolveAiRatingScope(aiDrilldownCurrentNodeId);
  const aiRating = aiSummaryRatings.get(aiRatingScope.key);

  // Order of the document rows in group-by-document mode
  const [groupSortBy, setGroupSortBy] = useState<GroupSortBy>('relevance');
  const [expansionCommand, setExpansionCommand] = useState<ExpansionCommand | undefined>(undefined);
  const [allGroupsExpanded, setAllGroupsExpanded] = useState(false);
  const handleToggleAllGroups = useCallback((expand: boolean) => {
    setExpansionCommand((prev) => ({ expand, id: (prev?.id ?? 0) + 1 }));
  }, []);

  // Score-filtered results (same threshold used throughout)
  const visibleResults = useMemo(() =>
    results.filter((r) => r.score >= minScore),
    [results, minScore]);

  // Build a compact snapshot of visible results for rating context
  const buildResultsSnapshot = useCallback(() =>
    visibleResults.slice(0, 20).map((r) => ({
      title: r.title,
      doc_id: r.doc_id,
      chunk_id: r.chunk_id,
      page_num: r.page_num || null,
      score: r.score,
      chunk_text: r.text || '',
    })),
    [visibleResults]
  );

  // Wrap submitRating so search-result ratings automatically include the
  // AI summary and results list in context for admin visibility
  const enrichedSubmitRating = useCallback(
    async (params: Parameters<typeof submitRating>[0]) => {
      const enrichedContext = {
        ...params.context,
        ai_summary: aiSummary || '',
        results_snapshot: buildResultsSnapshot(),
        ...(aiDrilldownTree ? { drilldown_tree: serializeDrilldownTree(aiDrilldownTree) } : {}),
      };
      return submitRating({ ...params, context: enrichedContext });
    },
    [submitRating, aiSummary, buildResultsSnapshot, aiDrilldownTree]
  );

  // Handlers for SearchResultFilters sub-component
  const handleOrgToggle = useCallback((org: string) => {
    isUserFilterAction.current = true;
    setFilteredOrgs(prev => prev.includes(org) ? prev.filter(o => o !== org) : [...prev, org]);
  }, []);

  const handleDocToggle = useCallback((docId: string) => {
    isUserFilterAction.current = true;
    setFilteredDocIds(prev => prev.includes(docId) ? prev.filter(d => d !== docId) : [...prev, docId]);
  }, []);

  const handleClearCarouselFilters = useCallback(() => {
    isUserFilterAction.current = true;
    setFilteredOrgs([]);
    setFilteredDocIds([]);
  }, []);

  // Reset carousel filters when a new search is performed.
  // searchId increments in App.tsx each time performSearch is called.
  // On initial mount prevSearchIdRef matches searchId, so no reset occurs
  // — this preserves URL-driven carousel filters on page load.
  useEffect(() => {
    if (prevSearchIdRef.current === searchId) return;
    prevSearchIdRef.current = searchId;
    setFilteredOrgs([]);
    setFilteredDocIds([]);
    const url = new URL(window.location.href);
    if (url.searchParams.has('carousel_org') || url.searchParams.has('carousel_doc')) {
      url.searchParams.delete('carousel_org');
      url.searchParams.delete('carousel_doc');
      window.history.replaceState(null, '', url.toString());
    }
  }, [searchId]);

  // On URL load with carousel filters, regenerate AI summary once results arrive
  useEffect(() => {
    if (!pendingUrlFilterRegen.current || results.length === 0 || !onRegenerateAiSummary) return;
    pendingUrlFilterRegen.current = false;
    const filtered = results
      .filter((r) => filteredOrgs.length === 0 || filteredOrgs.includes(r.organization || 'Unknown'))
      .filter((r) => filteredDocIds.length === 0 || filteredDocIds.includes(r.doc_id));
    onRegenerateAiSummary(filtered);
  }, [results]);

  // Regenerate AI summary and sync URL when user changes carousel filters
  useEffect(() => {
    if (!isUserFilterAction.current) return;
    isUserFilterAction.current = false;

    // Sync carousel filter state to URL
    const url = new URL(window.location.href);
    if (filteredOrgs.length > 0) url.searchParams.set('carousel_org', joinFilterValues(filteredOrgs));
    else url.searchParams.delete('carousel_org');
    if (filteredDocIds.length > 0) url.searchParams.set('carousel_doc', joinFilterValues(filteredDocIds));
    else url.searchParams.delete('carousel_doc');
    window.history.replaceState(null, '', url.toString());

    if (onRegenerateAiSummary) {
      if (filteredOrgs.length > 0 || filteredDocIds.length > 0) {
        const filtered = results
          .filter((r) => filteredOrgs.length === 0 || filteredOrgs.includes(r.organization || 'Unknown'))
          .filter((r) => filteredDocIds.length === 0 || filteredDocIds.includes(r.doc_id));
        onRegenerateAiSummary(filtered);
      } else {
        onRegenerateAiSummary(results);
      }
    }
  }, [filteredOrgs, filteredDocIds, results, onRegenerateAiSummary]);

  // Unique documents from visible results
  const uniqueDocuments = useMemo(() => {
    if (visibleResults.length === 0) return [];
    const getDocKey = (r: SearchResult) => {
      const title = r.title || '';
      const year = r.year || r.metadata?.year || '';
      const org = r.organization || r.metadata?.organization || '';
      return `${title}|${year}|${org}`;
    };
    const seen = new Set<string>();
    const docs: SearchResult[] = [];
    visibleResults.forEach((r) => {
      const key = getDocKey(r);
      if (key !== '||' && !seen.has(key)) {
        seen.add(key);
        docs.push(r);
      }
    });
    return docs;
  }, [visibleResults]);

  // How many visible result excerpts each document contributes; shown as a
  // badge on its carousel card.
  const documentResultCounts = useMemo(() => {
    const counts = new Map<string, number>();
    visibleResults.forEach((r) => counts.set(r.doc_id, (counts.get(r.doc_id) || 0) + 1));
    return counts;
  }, [visibleResults]);

  // Unique orgs with counts
  const uniqueOrgs = useMemo(() => {
    const orgCounts = new Map<string, number>();
    uniqueDocuments.forEach((doc) => {
      const org = doc.organization || 'Unknown';
      orgCounts.set(org, (orgCounts.get(org) || 0) + 1);
    });
    return Array.from(orgCounts.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([org, count]) => ({ org, count }));
  }, [uniqueDocuments]);

  // Live explanation of what the org result counts represent (documents behind
  // the most relevant excerpts). Derived from current search state, not
  // hardcoded, so it stays accurate if the page size changes.
  const coverageText = useMemo(
    () =>
      buildResultsCoverageText({
        excerptCount: visibleResults.length,
        documentCount: uniqueDocuments.length,
        orgCount: uniqueOrgs.length,
      }),
    [visibleResults.length, uniqueDocuments.length, uniqueOrgs.length],
  );

  // Documents filtered by selected orgs
  const filteredUniqueDocuments = useMemo(() =>
    filteredOrgs.length > 0
      ? uniqueDocuments.filter((doc) => filteredOrgs.includes(doc.organization || 'Unknown'))
      : uniqueDocuments,
    [uniqueDocuments, filteredOrgs]);

  const { ref: thumbnailsRef, canScrollLeft, canScrollRight, scroll: scrollThumbnails } =
    useCarouselScroll([filteredUniqueDocuments]);

  // Results filtered by org and document
  const displayedResults = useMemo(() =>
    results
      .filter((r) => filteredOrgs.length === 0 || filteredOrgs.includes(r.organization || 'Unknown'))
      .filter((r) => filteredDocIds.length === 0 || filteredDocIds.includes(r.doc_id)),
    [results, filteredOrgs, filteredDocIds]);

  const filterLabel = useMemo(() => {
    const parts: string[] = [];
    if (filteredOrgs.length > 0) parts.push(filteredOrgs.join(', '));
    if (filteredDocIds.length > 0) {
      const docTitles = filteredDocIds.map(id => {
        const doc = uniqueDocuments.find(d => d.doc_id === id);
        return doc?.title || 'Unknown Document';
      });
      parts.push(docTitles.join(', '));
    }
    return parts.length > 0 ? parts.join(' \u00b7 ') : null;
  }, [filteredOrgs, filteredDocIds, uniqueDocuments]);

  const hasActiveFilter = filteredOrgs.length > 0 || filteredDocIds.length > 0;
  const showFilters = visibleResults.length > 0 && uniqueDocuments.length > 1;

  const contentGridClass = `content-grid ${filtersExpanded ? '' : 'content-grid-no-filters'}`;
  const isInitialLoading = loading && results.length === 0;
  const aiSummaryVisible = isAiSummaryVisible(
    aiSummaryEnabled,
    effectiveResults,
    aiSummaryLoading,
    effectiveAiSummary,
  );

  const filtersPanelNode = filtersExpanded ? (
    <div className="global-filters-column">
      <FiltersPanel
        filtersExpanded={filtersExpanded}
        onClearFilters={onClearFilters}
        facets={facets}
        selectedFilters={selectedFilters}
        rangeFilters={rangeFilters}
        collapsedFilters={collapsedFilters}
        expandedFilterLists={expandedFilterLists}
        filterSearchTerms={filterSearchTerms}
        titleSearchResults={titleSearchResults}
        facetSearchResults={facetSearchResults}
        onRemoveFilter={onRemoveFilter}
        onToggleFilter={onToggleFilter}
        onFilterSearchTermChange={onFilterSearchTermChange}
        onToggleFilterListExpansion={onToggleFilterListExpansion}
        onFilterValuesChange={onFilterValuesChange}
        onRangeChange={onRangeChange}
        searchDenseWeight={searchDenseWeight}
        onSearchDenseWeightChange={onSearchDenseWeightChange}
        keywordBoostShortQueries={keywordBoostShortQueries}
        onKeywordBoostChange={onKeywordBoostChange}
        semanticHighlighting={semanticHighlighting}
        onSemanticHighlightingChange={onSemanticHighlightingChange}
        minScore={minScore}
        maxScore={maxScore}
        onMinScoreChange={onMinScoreChange}
        autoMinScore={autoMinScore}
        onAutoMinScoreToggle={onAutoMinScoreToggle}
        rerankEnabled={rerankEnabled}
        onRerankToggle={onRerankToggle}
        recencyBoostEnabled={recencyBoostEnabled}
        onRecencyBoostToggle={onRecencyBoostToggle}
        recencyWeight={recencyWeight}
        onRecencyWeightChange={onRecencyWeightChange}
        recencyScaleDays={recencyScaleDays}
        onRecencyScaleDaysChange={onRecencyScaleDaysChange}
        minChunkSize={minChunkSize}
        onMinChunkSizeChange={onMinChunkSizeChange}
        sectionTypes={sectionTypes}
        onSectionTypesChange={onSectionTypesChange}
        deduplicateEnabled={deduplicateEnabled}
        onDeduplicateToggle={onDeduplicateToggle}
        wideSearch={wideSearch}
        onWideSearchToggle={onWideSearchToggle}
        wideGroupSize={wideGroupSize}
        onWideGroupSizeChange={onWideGroupSizeChange}
        wideLimit={wideLimit}
        onWideLimitChange={onWideLimitChange}
        groupByDocument={groupByDocument}
        onGroupByDocumentToggle={onGroupByDocumentToggle}
        summaryLimitResults={summaryLimitResults}
        onSummaryLimitResultsChange={onSummaryLimitResultsChange}
        summaryMaxResults={summaryMaxResults}
        onSummaryMaxResultsChange={onSummaryMaxResultsChange}
        summaryTemperature={summaryTemperature}
        onSummaryTemperatureChange={onSummaryTemperatureChange}
        fieldBoostEnabled={fieldBoostEnabled}
        onFieldBoostToggle={onFieldBoostToggle}
        fieldBoostFields={fieldBoostFields}
        onFieldBoostFieldsChange={onFieldBoostFieldsChange}
      />
    </div>
  ) : null;

  if (isInitialLoading) {
    return (
      <div className="main-content">
        <MobileFiltersToggle
          filtersExpanded={filtersExpanded}
          activeFiltersCount={activeFiltersCount}
          onToggle={onToggleFiltersExpanded}
        />
        <div className={`${contentGridClass} search-panel-with-tab`}>
          {filtersPanelNode}
          <main className="results-section">
            <WanderingSpinner />
          </main>
        </div>
      </div>
    );
  }

  return (
    <div className="main-content">
      <MobileFiltersToggle
        filtersExpanded={filtersExpanded}
        activeFiltersCount={activeFiltersCount}
        onToggle={onToggleFiltersExpanded}
      />

      <div className={`${contentGridClass} search-panel-with-tab`}>
        {filtersPanelNode}

        <main className="results-section">
          <AiSummaryPanel
            enabled={aiSummaryVisible}
            aiSummaryCollapsed={aiSummaryCollapsed}
            aiSummaryExpanded={aiSummaryExpanded}
            aiSummaryLoading={aiSummaryLoading}
            aiSummary={effectiveAiSummary}
            results={aiSummaryResults.length > 0 ? aiSummaryResults : effectiveResults}
            aiPrompt={aiPrompt}
            showPromptModal={showPromptModal}
            translatedSummary={aiSummaryTranslatedText}
            translatedLang={aiSummaryTranslatedLang}
            isTranslating={!!aiSummaryTranslatingLang}
            translatingLang={aiSummaryTranslatingLang}
            translationError={aiSummaryTranslationError}
            onLanguageChange={onAiSummaryLanguageChange}
            onToggleCollapsed={onToggleCollapsed}
            onToggleExpanded={onToggleExpanded}
            onResultClick={onResultClick}
            onOpenPrompt={onOpenPrompt}
            onClosePrompt={onClosePrompt}
            drilldownStackDepth={aiDrilldownStackDepth}
            drilldownHighlight={aiDrilldownHighlight}
            onDrilldown={onAiDrilldown}
            onDrilldownBack={onAiDrilldownBack}
            drilldownTree={aiDrilldownTree}
            drilldownCurrentNodeId={aiDrilldownCurrentNodeId}
            onDrilldownNavigate={onAiDrilldownNavigate}
            onFindOutMore={onFindOutMore}
            findOutMoreLoading={findOutMoreLoading}
            findOutMoreActiveFact={findOutMoreActiveFact}
            requestShowGraph={requestShowGraph}
            dataSource={dataSource}
            summaryModelConfig={summaryModelConfig}
            isAuthenticated={isAuthenticated}
            onSaveResearch={onSaveResearch}
            saveResearchLoading={saveResearchLoading}
            saveResearchStatus={saveResearchStatus}
            onLoadPreviousResearch={onLoadPreviousResearch}
            onGlobalSummaryGenerated={onGlobalSummaryGenerated}
            onAddNodeToTree={onAddNodeToTree}
            onRemoveNodeFromTree={onRemoveNodeFromTree}
            addingNodeParentId={addingNodeParentId}
            onAddNodeClick={onAddNodeClick}
            onAddNodeCancel={onAddNodeCancel}
            ratingScore={aiRating?.score || 0}
            onRequestRatingModal={(selectedScore) => {
              setAiRatingModalInitialScore(aiRating?.score || selectedScore);
              setAiRatingModalOpen(true);
            }}
          />
          <AiSummaryRatingModal
            isOpen={aiRatingModalOpen}
            onClose={() => setAiRatingModalOpen(false)}
            initialScore={aiRatingModalInitialScore}
            rating={aiRating}
            onSubmit={(score, comment) => {
              submitAiRating({
                ratingType: 'ai_summary',
                referenceId: searchId,
                itemId: aiRatingScope.itemId,
                score,
                comment,
                context: {
                  query,
                  ai_summary: aiSummary || '',
                  results_snapshot: buildResultsSnapshot(),
                  link: window.location.href,
                  ...(aiDrilldownTree ? { drilldown_tree: serializeDrilldownTree(aiDrilldownTree) } : {}),
                },
              });
            }}
            onDelete={deleteAiRating}
          />

          <ResultsHeaderRow
            results={effectiveResults}
            query={query}
            aiSummary={effectiveAiSummary}
            aiSummaryLoading={aiSummaryLoading}
            dataSource={dataSource}
            showFixtureBadge={isFixtureActive}
            groupByDocument={groupByDocument}
            onGroupByDocumentToggle={onGroupByDocumentToggle}
            groupSortBy={groupSortBy}
            onGroupSortByChange={setGroupSortBy}
            allGroupsExpanded={allGroupsExpanded}
            onToggleAllGroups={handleToggleAllGroups}
          />
          {showFilters && (
            <SearchResultFilters
              uniqueOrgs={uniqueOrgs}
              coverageText={coverageText}
              filteredOrgs={filteredOrgs}
              onOrgToggle={handleOrgToggle}
              filteredDocIds={filteredDocIds}
              onDocToggle={handleDocToggle}
              filteredUniqueDocuments={filteredUniqueDocuments}
              documentResultCounts={documentResultCounts}
              selectedDomain={selectedDomain}
              hasActiveFilter={hasActiveFilter}
              filterLabel={filterLabel}
              thumbnailsRef={thumbnailsRef}
              canScrollLeft={canScrollLeft}
              canScrollRight={canScrollRight}
              scrollThumbnails={scrollThumbnails}
              onClearAll={handleClearCarouselFilters}
              hideDocumentStrip={groupByDocument}
            />
          )}
          <SearchResultsList
            results={hasActiveFilter && !isFixtureActive ? displayedResults : effectiveResults}
            minScore={hasActiveFilter ? 0 : minScore}
            groupByDocument={groupByDocument}
            defaultExpandedDocIds={filteredDocIds}
            thumbnailDataSource={selectedDomain}
            groupSortBy={groupSortBy}
            expansionCommand={expansionCommand}
            onAllExpandedChange={setAllGroupsExpanded}
            loading={loading}
            query={query}
            hasSearchRun={hasSearchRun}
            selectedDoc={selectedDoc}
            onResultClick={onResultClick}
            onOpenMetadata={onOpenMetadata}
            onLanguageChange={onLanguageChange}
            onRequestHighlight={onRequestHighlight}
            searchId={searchId}
            isAuthenticated={isAuthenticated}
            ratingsMap={searchResultRatings}
            onSubmitRating={enrichedSubmitRating}
            onDeleteRating={deleteRating}
          />
        </main>
      </div>
    </div>
  );
};
