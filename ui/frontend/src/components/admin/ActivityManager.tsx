import { WanderingSpinner } from '../WanderingSpinner';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import axios from 'axios';
import API_BASE_URL from '../../config';
import { SortableHeader } from '../documents/SortableHeader';
import { safeHref } from '../../utils/safeHref';

/** Collapse triple+ newlines to double newlines */
const cleanNewlines = (text: string): string => text.replace(/\n{3,}/g, '\n\n');

interface ActivityRow {
  id: string;
  user_id: string;
  user_email: string | null;
  user_display_name: string | null;
  search_id: string;
  query: string;
  filters: Record<string, any> | null;
  search_results: any[] | null;
  ai_summary: string | null;
  url: string | null;
  has_ratings: boolean;
  created_at: string;
  llm_model: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  // Pydantic serialises NUMERIC as a JSON number or a numeric string,
  // depending on the response model config. Accept either to avoid
  // brittle display logic.
  cost_usd: number | string | null;
}

interface ActivityResponse {
  items: ActivityRow[];
  total: number;
  page: number;
  page_size: number;
}

// ---------------------------------------------------------------------------
// Token usage column formatters
// ---------------------------------------------------------------------------

const NULL_CELL = '—';

/** Render token counts as "prompt / completion" with thousands separators. */
const formatTokens = (
  prompt: number | null,
  completion: number | null,
): string => {
  if (prompt == null && completion == null) return NULL_CELL;
  const fmt = (n: number | null) => (n == null ? NULL_CELL : n.toLocaleString());
  return `${fmt(prompt)} / ${fmt(completion)}`;
};

/** Render USD cost to 6 decimals (e.g. $0.000123) — keeps sub-cent values visible. */
const formatCost = (cost: number | string | null): string => {
  if (cost == null) return NULL_CELL;
  const n = typeof cost === 'string' ? parseFloat(cost) : cost;
  if (!Number.isFinite(n)) return NULL_CELL;
  return `$${n.toFixed(6)}`;
};

const formatDate = (iso: string) => {
  try {
    return new Date(iso).toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
};

// ---------------------------------------------------------------------------
// Chevron SVG icon for expand/collapse
// ---------------------------------------------------------------------------
const ChevronIcon: React.FC<{ expanded: boolean }> = ({ expanded }) => (
  <svg
    width="20"
    height="20"
    viewBox="0 0 20 20"
    fill="none"
    style={{
      transition: 'transform 0.2s ease',
      transform: expanded ? 'rotate(90deg)' : 'rotate(0deg)',
    }}
  >
    <path
      d="M7 5l5 5-5 5"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

// ---------------------------------------------------------------------------
// Shared helpers
// ---------------------------------------------------------------------------
const isUrl = (val: string): boolean =>
  /^https?:\/\//i.test(val) || /^www\./i.test(val);

const AutoLink: React.FC<{ value: string; style?: React.CSSProperties }> = ({ value, style }) => {
  if (isUrl(value)) {
    const href = value.startsWith('www.') ? `https://${value}` : value;
    return (
      <a href={href} target="_blank" rel="noopener noreferrer"
        style={{ color: '#1a73e8', wordBreak: 'break-all', ...style }}
        onClick={(e) => e.stopPropagation()}>{value}</a>
    );
  }
  return <span style={style}>{value}</span>;
};

/**
 * Build a citation renderer that creates clickable citation badges.
 * Each badge shows the document title on hover and links to the source.
 */
const CITE_SPLIT = /(\[\d+(?:\s*,\s*\d+)*\](?!\())/g;
const CITE_MATCH = /^\[(\d+(?:\s*,\s*\d+)*)\]$/;
const CITE_EXTRACT = /\[(\d+(?:,\s*\d+)*)\]/g;

const buildCitationBadge = (num: number, results: any[], i: number, j: number) => {
  const idx = num - 1;
  const r = idx >= 0 && idx < results.length ? results[idx] : null;
  if (r?.link) {
    const pageSuffix = r.page_num ? ', p.' + String(r.page_num) : '';
    const tip = (r.title || 'Untitled') + pageSuffix;
    return (
      <a key={`c${i}-${j}`} href={safeHref(r.link)} target="_blank" rel="noopener noreferrer"
        className="admin-citation-badge admin-citation-clickable" title={tip}
        onClick={(e) => e.stopPropagation()}>{num}</a>
    );
  }
  return <span key={`c${i}-${j}`} className="admin-citation-badge">{num}</span>;
};

const createCitationRenderer = (results: any[]) => {
  const render = (children: React.ReactNode): React.ReactNode => {
    return React.Children.map(children, (child) => {
      if (typeof child === 'string') {
        const parts = child.split(CITE_SPLIT);
        if (parts.length === 1) return child;
        return parts.map((part, i) => {
          const m = part.match(CITE_MATCH);
          if (m) {
            return m[1].split(',').map((n, j) =>
              buildCitationBadge(parseInt(n.trim(), 10), results, i, j),
            );
          }
          return part || null;
        });
      }
      if (React.isValidElement(child) && (child.props as any).children) {
        return React.cloneElement(
          child as React.ReactElement<any>,
          {},
          render((child.props as any).children),
        );
      }
      return child;
    });
  };
  return render;
};

/** Extract all cited numbers, map to results, group by document title */
const buildGroupedRefs = (summary: string, results: any[]) => {
  const cited = new Set<number>();
  let m: RegExpExecArray | null;
  const re = new RegExp(CITE_EXTRACT.source, 'g');
  while ((m = re.exec(summary)) !== null) {
    m[1].split(',').forEach((n) => cited.add(parseInt(n.trim(), 10)));
  }
  if (cited.size === 0 || !results?.length) return [];
  const groups = new Map<string, { title: string; org?: string; year?: string; refs: { num: number; result: any }[] }>();
  const order: string[] = [];
  const sorted = Array.from(cited).sort((a, b) => a - b);
  sorted.forEach((origNum, seqIdx) => {
    const idx = origNum - 1;
    if (idx < 0 || idx >= results.length) return;
    const r = results[idx];
    const key = r.title || `result-${idx}`;
    if (!groups.has(key)) {
      groups.set(key, { title: r.title || 'Untitled', org: r.organization, year: r.year, refs: [] });
      order.push(key);
    }
    groups.get(key)!.refs.push({ num: seqIdx + 1, result: r });
  });
  return order.map((k) => groups.get(k)!);
};

/** References section matching the main search view style */
const AdminReferences: React.FC<{ summary: string; results: any[] }> = ({ summary, results }) => {
  const groups = buildGroupedRefs(summary, results);
  if (groups.length === 0) return null;
  return (
    <div className="admin-references-section">
      <h4>References:</h4>
      {groups.map((g) => (
        <div key={g.title} className="admin-ref-group">
          <span>{g.title}{g.org && `, ${g.org}`}{g.year && `, ${g.year}`}</span>
          {' | '}
          {g.refs.map(({ num, result }, i) => (
            <React.Fragment key={num}>
              {i > 0 && ' '}
              {result.link ? (
                <a href={safeHref(result.link)} target="_blank" rel="noopener noreferrer"
                  className="admin-ref-link" onClick={(e) => e.stopPropagation()}>
                  <span className="admin-citation-badge admin-citation-clickable">{num}</span>
                  {result.page_num ? ` p.${result.page_num}` : ''}
                </a>
              ) : (
                <>
                  <span className="admin-citation-badge">{num}</span>
                  {result.page_num ? <span className="admin-ref-page"> p.{result.page_num}</span> : ''}
                </>
              )}
            </React.Fragment>
          ))}
        </div>
      ))}
    </div>
  );
};

// ---------------------------------------------------------------------------
// Context detail components (same patterns as RatingsManager)
// ---------------------------------------------------------------------------

/** Collapsible results snapshot — full result cards with clickable titles */
const ResultsSnapshotList: React.FC<{ results: any[] }> = ({ results }) => {
  const [expanded, setExpanded] = useState(false);
  if (!results || results.length === 0) return null;
  const visible = expanded ? results : results.slice(0, 3);

  return (
    <div style={{ marginTop: 12 }}>
      <div className="admin-context-label">
        Search Results ({results.length})
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {visible.map((r: any, i: number) => (
          <div key={i} className="admin-result-card">
            <div style={{ fontWeight: 600, marginBottom: 4 }}>
              {r.link || r.url ? (
                <a href={safeHref(r.link || r.url)} target="_blank" rel="noopener noreferrer"
                  className="admin-result-title-link"
                  onClick={(e) => e.stopPropagation()}>
                  {r.title || 'Untitled'}
                </a>
              ) : (
                <span style={{ color: '#1a1f36' }}>{r.title || 'Untitled'}</span>
              )}
            </div>
            <div className="admin-result-meta">
              {r.doc_id && <span>Doc: {r.doc_id}</span>}
              {r.chunk_id && <><span className="admin-meta-sep">|</span><span>Chunk: {r.chunk_id}</span></>}
              {r.page_num && <><span className="admin-meta-sep">|</span><span>Page {r.page_num}</span></>}
              {r.score != null && (
                <><span className="admin-meta-sep">|</span>
                <span>Score: {typeof r.score === 'number' ? r.score.toFixed(3) : r.score}</span></>
              )}
            </div>
            {r.chunk_text && (
              <div className="admin-result-chunk-text">
                {cleanNewlines(r.chunk_text)}
              </div>
            )}
          </div>
        ))}
      </div>
      {results.length > 3 && (
        <button
          onClick={(e) => { e.stopPropagation(); setExpanded((prev) => !prev); }}
          className="admin-show-more-btn"
        >
          {expanded ? 'Show less' : `Show ${results.length - 3} more...`}
        </button>
      )}
    </div>
  );
};

// ---------------------------------------------------------------------------
// Heatmap cell-counts table
// ---------------------------------------------------------------------------
/**
 * Render a dict of `{ "rowLabel::colLabel": count }` as an HTML table.
 * Falls back to a flat key-value list when keys don't follow the `::` pattern.
 */
const HeatmapCellCountsTable: React.FC<{ counts: Record<string, number> }> = ({ counts }) => {
  if (!counts || typeof counts !== 'object' || Object.keys(counts).length === 0) return null;

  // Parse row/col from cell keys (format: "RowValue::ColValue")
  const rowSet = new Set<string>();
  const colSet = new Set<string>();
  const parsed: { row: string; col: string; count: number }[] = [];
  let hasSeparator = false;

  for (const [key, count] of Object.entries(counts)) {
    const sep = key.indexOf('::');
    if (sep > -1) {
      hasSeparator = true;
      const row = key.slice(0, sep);
      const col = key.slice(sep + 2);
      rowSet.add(row);
      colSet.add(col);
      parsed.push({ row, col, count: Number(count) });
    }
  }

  // If no `::` separator found, render as simple key-value pairs
  if (!hasSeparator) {
    return (
      <div style={{ marginTop: 12 }}>
        <div className="admin-context-label">Cell Counts</div>
        <div className="admin-filters-block">
          {Object.entries(counts).map(([key, val]) => (
            <React.Fragment key={key}>
              <span className="admin-filter-key">{key}:</span>
              <span className="admin-filter-value">{String(val)}</span>
            </React.Fragment>
          ))}
        </div>
      </div>
    );
  }

  const rows = Array.from(rowSet).sort();
  const cols = Array.from(colSet).sort();

  // Build a lookup map
  const lookup = new Map<string, number>();
  for (const p of parsed) lookup.set(p.row + '::' + p.col, p.count);

  return (
    <div style={{ marginTop: 12 }}>
      <div className="admin-context-label">Cell Counts</div>
      <div style={{ overflowX: 'auto', maxWidth: '100%' }}>
        <table className="heatmap-counts-table">
          <thead>
            <tr>
              <th></th>
              {cols.map((c) => <th key={c}>{c}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r}>
                <td className="heatmap-counts-row-label">{r}</td>
                {cols.map((c) => {
                  const v = lookup.get(r + '::' + c) ?? 0;
                  return <td key={c} className={v === 0 ? 'zero' : ''}>{v}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

/** Render AI summary as markdown with clickable citation badges and references */
const AiSummaryBlock: React.FC<{ summary: string; results?: any[] }> = ({ summary, results = [] }) => {
  if (!summary) return null;
  const renderCitations = createCitationRenderer(results);

  return (
    <div style={{ marginTop: 12 }}>
      <div className="admin-context-label">AI Summary</div>
      <div className="admin-summary-block">
        <ReactMarkdown
          components={{
            a: ({ node, ...props }) => (
              <a {...props} target="_blank" rel="noopener noreferrer"
                style={{ color: '#1a73e8' }} onClick={(e) => e.stopPropagation()} />
            ),
            p: ({ node, children, ...props }) => (
              <p style={{ marginBottom: '0.6rem', lineHeight: '1.6' }} {...props}>
                {renderCitations(children)}
              </p>
            ),
            li: ({ node, children, ...props }) => (
              <li style={{ marginBottom: '0.3rem' }} {...props}>
                {renderCitations(children)}
              </li>
            ),
            ul: ({ node, ...props }) => <ul style={{ paddingLeft: '1.2rem', marginBottom: '0.6rem' }} {...props} />,
            ol: ({ node, ...props }) => <ol style={{ paddingLeft: '1.2rem', marginBottom: '0.6rem' }} {...props} />,
            h1: ({ node, ...props }) => <h4 style={{ marginTop: '0.8rem', marginBottom: '0.4rem' }} {...props} />,
            h2: ({ node, ...props }) => <h4 style={{ marginTop: '0.8rem', marginBottom: '0.4rem' }} {...props} />,
            h3: ({ node, ...props }) => <h5 style={{ marginTop: '0.6rem', marginBottom: '0.3rem' }} {...props} />,
          }}
        >
          {cleanNewlines(summary)}
        </ReactMarkdown>
        {results.length > 0 && <AdminReferences summary={summary} results={results} />}
      </div>
    </div>
  );
};

/** Display filters as key-value pairs */
/** Keys stored in filters JSONB that have dedicated display components */
const FILTERS_EXCLUDE_KEYS = new Set(['timing', 'drilldown_tree', 'searches']);

const FiltersBlock: React.FC<{ filters: Record<string, any> }> = ({ filters }) => {
  if (!filters || Object.keys(filters).length === 0) return null;
  const entries = Object.entries(filters).filter(
    ([key, val]) => val != null && val !== '' && !(Array.isArray(val) && val.length === 0)
      && !FILTERS_EXCLUDE_KEYS.has(key)
  );
  if (entries.length === 0) return null;

  return (
    <div style={{ marginTop: 12 }}>
      <div className="admin-context-label">Filters Applied</div>
      <div className="admin-filters-block">
        {entries.map(([key, val]) => (
          <React.Fragment key={key}>
            <span className="admin-filter-key">{key.replace(/_/g, ' ')}:</span>
            <span className="admin-filter-value">
              {typeof val === 'string' && isUrl(val) ? (
                <AutoLink value={val} />
              ) : Array.isArray(val) ? (
                val.join(', ')
              ) : typeof val === 'object' ? (
                JSON.stringify(val)
              ) : (
                String(val)
              )}
            </span>
          </React.Fragment>
        ))}
      </div>
    </div>
  );
};

/** Render timing information from the filters.timing sub-object */
const TimingBar: React.FC<{ timing: Record<string, number> }> = ({ timing }) => {
  if (!timing || typeof timing !== 'object') return null;
  const entries = Object.entries(timing).filter(([, v]) => v != null && typeof v === 'number');
  if (entries.length === 0) return null;

  const labelMap: Record<string, string> = {
    search_duration_ms: 'Search',
    summary_duration_ms: 'Summary',
    heatmap_duration_ms: 'Heatmap',
  };

  return (
    <div className="activity-timing-bar">
      {entries.map(([key, ms]) => (
        <span key={key}>{labelMap[key] || key}: {(ms / 1000).toFixed(2)}s</span>
      ))}
    </div>
  );
};

/** Recursive display of a serialized drilldown tree */
const DrilldownTreeDisplay: React.FC<{ node: any; depth?: number }> = ({ node, depth = 0 }) => {
  if (!node || typeof node !== 'object') return null;
  const label = node.label || node.id || '(root)';
  const children = Array.isArray(node.children) ? node.children : [];

  return (
    <ul className="drilldown-tree-list" style={depth === 0 ? { paddingLeft: 0 } : undefined}>
      <li>{label}</li>
      {children.map((child: any, i: number) => (
        <DrilldownTreeDisplay key={child.id || i} node={child} depth={depth + 1} />
      ))}
    </ul>
  );
};

/** A single expandable result card showing title + truncated/full text */
const ExpandableResultCard: React.FC<{ result: any; isLast: boolean }> = ({ result, isLast }) => {
  const [expanded, setExpanded] = useState(false);
  const text = result.text || '';
  const isLong = text.length > 200;

  return (
    <div style={{ fontSize: '0.8rem', padding: '4px 0', borderBottom: isLast ? 'none' : '1px solid #eee' }}>
      <div style={{ fontWeight: 600, color: '#1a1f36' }}>{result.title || 'Untitled'}</div>
      {text && (
        <div style={{ color: '#555', marginTop: 2 }}>
          {expanded || !isLong ? text : text.slice(0, 200) + '...'}
          {isLong && (
            <button
              onClick={(e) => { e.stopPropagation(); setExpanded((p) => !p); }}
              style={{
                background: 'none', border: 'none', color: '#1a73e8', cursor: 'pointer',
                fontSize: '0.76rem', padding: '0 4px', marginLeft: 4,
              }}
            >
              {expanded ? 'less' : 'more'}
            </button>
          )}
        </div>
      )}
    </div>
  );
};

/** A single collapsible search query with its results */
const AssistantSearchQueryItem: React.FC<{ search: any }> = ({ search }) => {
  const [expanded, setExpanded] = useState(false);
  const results = Array.isArray(search.results) ? search.results : [];

  return (
    <div style={{ borderRadius: 4, overflow: 'hidden' }}>
      <div
        style={{
          display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          padding: '6px 10px', background: '#f8f9fa',
          fontSize: '0.84rem', cursor: results.length > 0 ? 'pointer' : 'default',
        }}
        onClick={(e) => { e.stopPropagation(); if (results.length > 0) setExpanded((p) => !p); }}
      >
        <span style={{ display: 'flex', alignItems: 'center', gap: 6, color: '#1a1f36' }}>
          {results.length > 0 && (
            <ChevronIcon expanded={expanded} />
          )}
          {search.query}
        </span>
        <span style={{ color: '#666', fontSize: '0.78rem', marginLeft: 12, whiteSpace: 'nowrap' }}>
          {search.resultCount} results
        </span>
      </div>
      {expanded && results.length > 0 && (
        <div style={{ padding: '4px 10px 8px 30px', background: '#fdfdfd', display: 'flex', flexDirection: 'column', gap: 4 }}>
          {results.map((r: any, j: number) => (
            <ExpandableResultCard key={j} result={r} isLast={j === results.length - 1} />
          ))}
        </div>
      )}
    </div>
  );
};

/** Display assistant search queries with result counts, collapsed by default */
const AssistantSearchQueries: React.FC<{ searches: any[] }> = ({ searches }) => {
  if (!searches || searches.length === 0) return null;
  return (
    <div style={{ marginTop: 12 }}>
      <div className="admin-context-label">
        Search Queries ({searches.length})
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {searches.map((s: any, i: number) => (
          <AssistantSearchQueryItem key={i} search={s} />
        ))}
      </div>
    </div>
  );
};

/** Check if activity is an assistant type (check both type and legacy mode field) */
const isAssistantType = (row: ActivityRow): boolean => {
  const t = row.filters?.type || row.filters?.mode || '';
  return t === 'assistant-basic' || t === 'assistant-deep-research';
};

/** Render search results block — heatmap cell counts vs standard list */
const SearchResultsBlock: React.FC<{ row: ActivityRow }> = ({ row }) => {
  if (isAssistantType(row)) return null;
  if (!row.search_results || !Array.isArray(row.search_results) || row.search_results.length === 0) return null;
  const isHeatmapSingle = row.filters?.type === 'heatmap'
    && row.search_results.length === 1
    && typeof row.search_results[0] === 'object'
    && !Array.isArray(row.search_results[0]);
  return isHeatmapSingle
    ? <HeatmapCellCountsTable counts={row.search_results[0]} />
    : <ResultsSnapshotList results={row.search_results} />;
};

/** Full context panel for an activity row */
const ActivityContextPanel: React.FC<{ row: ActivityRow }> = ({ row }) => {
  const hasAny = row.ai_summary || (row.search_results && row.search_results.length > 0) ||
    (row.filters && Object.keys(row.filters).length > 0) || row.url;

  if (!hasAny) {
    return <span className="admin-no-data">No detail data</span>;
  }

  const assistant = isAssistantType(row);

  return (
    <div>
      {row.url && (
        <div style={{ fontSize: '0.82rem', marginBottom: 4 }}>
          <span className="admin-context-key">URL: </span>
          <AutoLink value={row.url} />
        </div>
      )}
      <div style={{ fontSize: '0.78rem', color: '#999', marginBottom: 2 }}>
        Search ID: {row.search_id}
      </div>
      {assistant && row.query && (
        <div style={{ marginTop: 8, marginBottom: 4 }}>
          <div className="admin-context-label">User Query</div>
          <div style={{ fontSize: '0.88rem', color: '#1a1f36', fontWeight: 500, padding: '4px 0' }}>
            {row.query}
          </div>
        </div>
      )}
      {row.filters && <FiltersBlock filters={row.filters} />}
      {assistant && row.filters?.searches && (
        <AssistantSearchQueries searches={row.filters.searches} />
      )}
      {row.ai_summary && (
        <AiSummaryBlock summary={row.ai_summary}
          results={Array.isArray(row.search_results) ? row.search_results : []} />
      )}
      {row.filters?.drilldown_tree && (
        <div style={{ marginTop: 8 }}>
          <div className="admin-context-label">AI Summary Tree</div>
          <DrilldownTreeDisplay node={row.filters.drilldown_tree} />
        </div>
      )}
      <SearchResultsBlock row={row} />
    </div>
  );
};

// ---------------------------------------------------------------------------
// Filter popover for categorical columns
// ---------------------------------------------------------------------------
// Static filter options — user_email is dynamic (computed from data), type from known set
const STATIC_FILTER_OPTIONS: Record<string, string[]> = {
  type: [
    'search',
    'heatmap',
    'chat',
    'assistant-basic',
    'assistant-deep-research',
    'brief',
    'highlight',
    'evaluation',
    'mcp-assistant',
    'a2a-assistant',
    'translation',
    'pipeline',
  ],
};

interface FilterPopoverProps {
  column: string;
  position: { top: number; left: number };
  currentValue: string;
  onApply: (column: string, value: string) => void;
  onClear: (column: string) => void;
  onClose: () => void;
}

const FilterPopover: React.FC<FilterPopoverProps & { options?: string[] }> = ({
  column,
  position,
  currentValue,
  onApply,
  onClear,
  onClose,
  options: optionsProp,
}) => {
  const popoverRef = useRef<HTMLDivElement>(null);
  const options = optionsProp || STATIC_FILTER_OPTIONS[column] || [];

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [onClose]);

  return (
    <div
      ref={popoverRef}
      className="filter-popover"
      style={{ position: 'fixed', top: position.top, left: position.left, zIndex: 1100 }}
    >
      <div className="filter-popover-header">
        <span>Filter {column.replace(/_/g, ' ')}</span>
        <button className="filter-popover-close" onClick={onClose} aria-label="Close filter">×</button>
      </div>
      <div className="filter-popover-content">
        <div className="filter-list">
          <div
            className={`filter-list-item ${!currentValue ? 'selected' : ''}`}
            onClick={() => { onClear(column); onClose(); }}
          >
            <span>All</span>
          </div>
          {options.map((opt) => (
            <div
              key={opt}
              className={`filter-list-item ${currentValue === opt ? 'selected' : ''}`}
              onClick={() => { onApply(column, opt); onClose(); }}
            >
              <span>{opt}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Client-side filter helpers (extracted to reduce cognitive complexity)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

const ActivityManager: React.FC = () => {
  const [rows, setRows] = useState<ActivityRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize] = useState(25);
  const [search, setSearch] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [sortBy, setSortBy] = useState('created_at');
  const [order, setOrder] = useState<'asc' | 'desc'>('desc');
  const [exporting, setExporting] = useState(false);
  const [expandedRows, setExpandedRows] = useState<Set<string>>(new Set());
  const [columnFilters, setColumnFilters] = useState<Record<string, string>>({});
  const [activeFilterColumn, setActiveFilterColumn] = useState<string | null>(null);
  const [filterPopoverPosition, setFilterPopoverPosition] = useState({ top: 0, left: 0 });

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const toggleRow = (id: string) => {
    setExpandedRows((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const fetchActivity = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const params: Record<string, any> = { page, page_size: pageSize, sort_by: sortBy, order };
      if (search) params.search = search;
      const uf = columnFilters['user_email'];
      if (uf) params.user_email = uf;
      const resp = await axios.get<ActivityResponse>(`${API_BASE_URL}/activity/all`, { params });
      setRows(resp.data.items); setTotal(resp.data.total);
    } catch { setError('Failed to load activity'); }
    finally { setLoading(false); }
  }, [page, pageSize, search, sortBy, order, columnFilters]);

  useEffect(() => { fetchActivity(); }, [fetchActivity]);
  useEffect(() => { setExpandedRows(new Set()); }, [page, search, sortBy, order]);

  const handleSort = (col: string) => {
    if (sortBy === col) setOrder((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    else { setSortBy(col); setOrder('desc'); }
    setPage(1);
  };

  const handleSearchSubmit = (e: React.FormEvent) => { e.preventDefault(); setSearch(searchInput); setPage(1); };

  const handleSearchInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setSearchInput(e.target.value);
    if (!e.target.value) { setSearch(''); setPage(1); }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const resp = await axios.get<Blob>(`${API_BASE_URL}/activity/export`, { responseType: 'blob' });
      const url = URL.createObjectURL(resp.data);
      const a = document.createElement('a');
      a.href = url; a.download = 'activity_export.xlsx';
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(url);
    } catch { setError('Export failed'); }
    finally { setExporting(false); }
  };

  const handleFilterClick = useCallback((column: string, event: React.MouseEvent<HTMLButtonElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    setFilterPopoverPosition({ top: rect.bottom + 4, left: Math.max(8, rect.left - 60) });
    setActiveFilterColumn((prev) => (prev === column ? null : column));
  }, []);

  const hasActiveFilter = useCallback((column: string) => !!columnFilters[column], [columnFilters]);

  // Server-side filter columns trigger a page reset + re-fetch
  const SERVER_FILTER_COLUMNS = new Set(['user_email']);

  const handleApplyFilter = useCallback((column: string, value: string) => {
    setColumnFilters((prev) => ({ ...prev, [column]: value }));
    if (SERVER_FILTER_COLUMNS.has(column)) setPage(1);
  }, []);

  const handleClearFilter = useCallback((column: string) => {
    setColumnFilters((prev) => {
      const next = { ...prev };
      delete next[column];
      return next;
    });
    if (SERVER_FILTER_COLUMNS.has(column)) setPage(1);
  }, []);

  const getResultCount = (row: ActivityRow): number => {
    if (!row.search_results || !Array.isArray(row.search_results)) return 0;
    return row.search_results.length;
  };

  const hasDetail = (r: ActivityRow) =>
    !!(r.ai_summary || (r.search_results && r.search_results.length > 0) ||
       (r.filters && Object.keys(r.filters).length > 0) || r.url);

  // Client-side filtering for type column (stored in filters.type JSONB)
  const filteredRows = React.useMemo(() => {
    const typeFilter = columnFilters['type'];
    if (!typeFilter) return rows;
    return rows.filter((r) => (r.filters?.type || r.filters?.mode || 'search') === typeFilter);
  }, [rows, columnFilters]);

  // Dynamic user email options from current data
  const uniqueUsers = React.useMemo(() => {
    const emails = new Set<string>();
    rows.forEach((r) => { if (r.user_email) emails.add(r.user_email); });
    return Array.from(emails).sort();
  }, [rows]);

  const getFilterOptions = (column: string): string[] => {
    if (column === 'user_email') return uniqueUsers;
    return STATIC_FILTER_OPTIONS[column] || [];
  };

  return (
    <div className="admin-section" style={{ position: 'relative' }}>
      {error && (
        <div className="auth-error">
          {error}
          <button className="auth-error-dismiss" onClick={() => setError('')}>&times;</button>
        </div>
      )}

      <div className="admin-controls" style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
        <form onSubmit={handleSearchSubmit} className="admin-search-form">
          <input type="text" placeholder="Search by email or query..." value={searchInput}
            onChange={handleSearchInputChange} className="admin-search-input"
            style={{ padding: '0.4rem 0.6rem', borderRadius: '4px', border: '1px solid #ccc', fontSize: '0.85rem' }} />
          <button type="submit" className="btn-sm" style={{ padding: '0.4rem 0.8rem' }}>Search</button>
        </form>
        <button className="admin-download-button" onClick={handleExport} disabled={exporting} style={{ marginLeft: 'auto' }}>
          <span className="admin-download-icon" aria-hidden="true">
            <svg viewBox="0 0 20 20" focusable="false">
              <path d="M10 2a1 1 0 0 1 1 1v7.59l2.3-2.3a1 1 0 1 1 1.4 1.42l-4 4a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.42l2.3 2.3V3a1 1 0 0 1 1-1zm-6 12a1 1 0 0 1 1 1v2h10v-2a1 1 0 1 1 2 0v3a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-3a1 1 0 0 1 1-1z" fill="currentColor" />
            </svg>
          </span>
          {exporting ? 'Downloading...' : 'Download Activity'}
        </button>
      </div>

      <p className="text-muted" style={{ marginBottom: '0.5rem', fontSize: '0.85rem' }}>
        {total} activit{total !== 1 ? 'ies' : 'y'} found
      </p>

      {loading ? (
        <WanderingSpinner label="Loading activity" />
      ) : (
        <>
          <div style={{ overflowX: 'auto' }}>
            <table className="admin-table">
              <thead>
                <tr>
                  <th style={{ width: 40 }}></th>
                  <SortableHeader columnKey="created_at" label="Date" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="type" label="Type" filterable sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="user_email" label="User" filterable sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="query" label="Query" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="results" label="# Results" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="search_time" label="Search" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="summary_time" label="Summary" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="heatmap_time" label="Heatmap" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="llm_model" label="Model" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="total_tokens" label="Tokens (in/out)" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                  <SortableHeader columnKey="cost_usd" label="Cost (USD)" sortField={sortBy} sortDirection={order}
                    onSort={handleSort} onFilterClick={handleFilterClick} hasActiveFilter={hasActiveFilter} />
                </tr>
              </thead>
              <tbody>
                {filteredRows.length === 0 ? (
                  <tr><td colSpan={12} style={{ textAlign: 'center', padding: '1.5rem', color: '#888' }}>No activity found</td></tr>
                ) : (
                  filteredRows.map((r) => {
                    const isExpanded = expandedRows.has(r.id);
                    return (
                      <React.Fragment key={r.id}>
                        <tr className={`${hasDetail(r) ? 'admin-expandable-row' : ''} ${isExpanded ? 'admin-expanded-parent' : ''}`}
                          onClick={() => hasDetail(r) && toggleRow(r.id)}>
                          <td style={{ textAlign: 'center', padding: '0.4rem' }}>
                            {hasDetail(r) ? (
                              <span className="admin-expand-icon">
                                <ChevronIcon expanded={isExpanded} />
                              </span>
                            ) : ''}
                          </td>
                          <td style={{ whiteSpace: 'nowrap', fontSize: '0.82rem' }}>{formatDate(r.created_at)}</td>
                          <td style={{ fontSize: '0.82rem', textTransform: 'capitalize' }}>{r.filters?.type || r.filters?.mode || 'search'}</td>
                          <td style={{ fontSize: '0.82rem' }}>{r.user_email || r.user_display_name || '-'}</td>
                          <td style={{ fontSize: '0.82rem', maxWidth: '280px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={r.query}>{r.query}</td>
                          <td style={{ textAlign: 'center', fontSize: '0.82rem' }}>{getResultCount(r)}</td>
                          <td style={{ textAlign: 'right', fontSize: '0.82rem', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                            {r.filters?.timing?.search_duration_ms != null
                              ? (r.filters.timing.search_duration_ms / 1000).toFixed(2) + 's' : '-'}
                          </td>
                          <td style={{ textAlign: 'right', fontSize: '0.82rem', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                            {r.filters?.timing?.summary_duration_ms != null
                              ? (r.filters.timing.summary_duration_ms / 1000).toFixed(2) + 's' : '-'}
                          </td>
                          <td style={{ textAlign: 'right', fontSize: '0.82rem', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                            {r.filters?.timing?.heatmap_duration_ms != null
                              ? (r.filters.timing.heatmap_duration_ms / 1000).toFixed(2) + 's' : '-'}
                          </td>
                          <td style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}>
                            {r.llm_model || NULL_CELL}
                          </td>
                          <td style={{ textAlign: 'right', fontSize: '0.82rem', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                            {formatTokens(r.prompt_tokens, r.completion_tokens)}
                          </td>
                          <td style={{ textAlign: 'right', fontSize: '0.82rem', fontFamily: 'monospace', whiteSpace: 'nowrap' }}>
                            {formatCost(r.cost_usd)}
                          </td>
                        </tr>
                        {isExpanded && (
                          <tr className="admin-expanded-detail">
                            <td colSpan={12} className="admin-expanded-cell">
                              <ActivityContextPanel row={r} />
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {activeFilterColumn && (
            <FilterPopover
              column={activeFilterColumn}
              position={filterPopoverPosition}
              currentValue={columnFilters[activeFilterColumn] || ''}
              options={getFilterOptions(activeFilterColumn)}
              onApply={handleApplyFilter}
              onClear={handleClearFilter}
              onClose={() => setActiveFilterColumn(null)}
            />
          )}

          {totalPages > 1 && (
            <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '0.5rem', marginTop: '0.75rem' }}>
              <button className="btn-sm" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>&larr; Prev</button>
              <span style={{ fontSize: '0.85rem' }}>Page {page} of {totalPages}</span>
              <button className="btn-sm" disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))}>Next &rarr;</button>
            </div>
          )}
        </>
      )}
    </div>
  );
};

export default ActivityManager;
