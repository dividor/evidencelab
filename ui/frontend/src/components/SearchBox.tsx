import React from 'react';
import { AutoGrowTextarea } from './AutoGrowTextarea';

interface SearchBoxProps {
  isActive: boolean;
  hasSearched: boolean;
  query: string;
  loading: boolean;
  searchError: string | null;
  onQueryChange: (value: string) => void;
  onSubmit: (event: React.FormEvent<HTMLFormElement>) => void;
  onShowFilters?: () => void;
  datasetName?: string;
  documentCount?: number;
  exampleQueries?: string[];
  onExampleQueryClick?: (query: string) => void;
  greetingMessage?: string;
  /** False until the selected model combo is applied; Search waits until then. */
  modelsReady?: boolean;
}

/**
 * The search box's placeholder. On a phone it is short; on the landing page a
 * configured greeting replaces it; otherwise it names the dataset's size.
 */
export const searchPlaceholder = ({
  isLanding,
  greetingMessage,
  datasetName,
  documentCount,
}: {
  isLanding: boolean;
  greetingMessage?: string;
  datasetName?: string;
  documentCount?: number;
}): string => {
  const isMobile = typeof window !== 'undefined' && window.innerWidth <= 768;
  const defaultPlaceholder = isMobile
    ? 'Explore ...'
    : datasetName && documentCount
      ? `Search ${documentCount.toLocaleString()} ${datasetName}`
      : 'Search documents';
  return isLanding && greetingMessage?.trim() && !isMobile
    ? greetingMessage.trim()
    : defaultPlaceholder;
};

/** The search button's text: a wave of letters while a search runs. */
export const SearchButtonText: React.FC<{ loading: boolean }> = ({ loading }) => {
  if (!loading) return <>Search</>;
  return (
    <>
      {Array.from('Searching...').map((char, index) => (
        <span
          key={index}
          className="wave-char"
          style={{ animationDelay: `${index * 0.1}s` }}
        >
          {char}
        </span>
      ))}
    </>
  );
};

export const SearchBox = ({
  isActive,
  hasSearched,
  query,
  loading,
  searchError,
  onQueryChange,
  onSubmit,
  onShowFilters,
  datasetName,
  documentCount,
  exampleQueries,
  onExampleQueryClick,
  greetingMessage,
  modelsReady = true,
}: SearchBoxProps) => {
  if (!isActive) {
    return null;
  }

  const isLanding = !hasSearched;
  const placeholder = searchPlaceholder({ isLanding, greetingMessage, datasetName, documentCount });

  return (
    <div
      className={`search-container ${
        isLanding ? 'search-container-landing' : 'search-container-results'
      }`}
    >
      {isLanding ? (
        <div className="search-landing-content">
          <form onSubmit={onSubmit} className="search-form">
            <div className="search-input-column">
              <div className="search-input-wrapper">
                <AutoGrowTextarea
                  rows={1}
                  submitOnEnter
                  aria-label="Search query"
                  value={query}
                  onChange={(event) => onQueryChange(event.target.value)}
                  placeholder={placeholder}
                  className="search-input"
                />
                {onShowFilters && (
                  <button
                    type="button"
                    className="search-input-filters"
                    onClick={onShowFilters}
                    aria-label="Filters"
                  >
                    <svg width="20" height="20" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
                      <path d="M1 3h14M4 8h8M6 13h4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
                    </svg>
                    <span className="search-input-filters-label">Filters</span>
                  </button>
                )}
              </div>
              {exampleQueries && exampleQueries.length > 0 && (
                <div className="search-examples">
                  <span className="search-examples-label">Try:</span>
                  {exampleQueries.map((q) => (
                    <button
                      key={q}
                      type="button"
                      className="search-example-chip"
                      onClick={() => onExampleQueryClick?.(q)}
                    >
                      {q}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <button type="submit" disabled={loading || !modelsReady} className="search-button">
              <SearchButtonText loading={loading} />
            </button>
          </form>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="search-form">
          <AutoGrowTextarea
            rows={1}
            submitOnEnter
            aria-label="Search query"
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder={placeholder}
            className="search-input"
          />
          <button type="submit" disabled={loading || !modelsReady} className="search-button">
            <SearchButtonText loading={loading} />
          </button>
        </form>
      )}
      {searchError && <div className="search-error">⚠️ {searchError}</div>}
    </div>
  );
};
