import React, { useMemo } from 'react';
import { SourceReference } from '../../types/api';
import { BriefReference, BriefReferenceGroup, ReferenceGrouping } from './briefTypes';
import type { LinkTarget, ReferenceExcerpt } from '../../utils/exportResultsToDocx';
import { CitationExcerpt } from '../citations/CitationExcerpt';
import { passageExcerpts, sourceCopiesById } from './referenceExcerpts';

/** Where the Word export's links point. */
export const WORD_LINK_OPTIONS: Array<{ value: LinkTarget; label: string; title: string }> = [
  {
    value: 'source',
    label: 'Source document',
    title: "Links open each document at its source (its own PDF or report page), at the cited page",
  },
  {
    value: 'evidence_lab',
    label: 'Evidence Lab',
    title: 'Links open the copy of each document in Evidence Lab, at the cited page',
  },
];

/** Radio buttons: where the Word export's links point. */
const WordLinkChoice: React.FC<{ value: LinkTarget; onChange: (value: LinkTarget) => void }> = ({
  value,
  onChange,
}) => (
  <div className="brief-footnotes-word-links" role="radiogroup" aria-label="Word export links point to">
    <span className="brief-footnotes-word-links-label">Word links to</span>
    {WORD_LINK_OPTIONS.map((option) => (
      <label className="brief-footnotes-group-toggle" key={option.value} title={option.title}>
        <input
          type="radio"
          name="brief-word-link-target"
          checked={value === option.value}
          onChange={() => onChange(option.value)}
        />
        {option.label}
      </label>
    ))}
  </div>
);

// The two "Group by document" options offered above the References list. They
// are exclusive: ticking one clears the other, and clearing both returns to
// one row per cited passage.
export const REFERENCE_GROUPING_LABELS: Record<
  Exclude<ReferenceGrouping, 'passage'>,
  string
> = {
  'document-multiple': 'Group by document (multiple per document)',
  'document-single': 'Group by document (single per document)',
};

const GROUPING_OPTIONS = Object.keys(REFERENCE_GROUPING_LABELS) as Array<
  keyof typeof REFERENCE_GROUPING_LABELS
>;

/** The label of the checkbox that shows each citation's excerpt. */
export const REFERENCE_EXCERPTS_LABEL = 'Include excerpt with reference';

type SourceClick = (source: SourceReference) => void;
type ExcerptsOf = (reference: BriefReference) => ReferenceExcerpt[];

/** One passage's excerpt under its reference: a grey line with its label and
 *  heading path, then the text with the spans its hover card highlights. */
const ExcerptBlock: React.FC<{ excerpt: ReferenceExcerpt; label?: React.ReactNode }> = ({
  excerpt,
  label,
}) => (
  <div className="brief-footnote-excerpt">
    {(label || excerpt.section) && (
      <div className="brief-footnote-excerpt-meta">
        {label}
        {label && excerpt.section ? ' · ' : ''}
        {excerpt.section}
      </div>
    )}
    <CitationExcerpt text={excerpt.text} matches={excerpt.matches} />
  </div>
);

const clickSource = (onSourceClick: SourceClick, source?: SourceReference | null) =>
  (e: React.MouseEvent) => {
    e.preventDefault();
    if (source) onSourceClick(source);
  };

// "[1] Title, p.32" — or just "[1] Title" for a document-level reference —
// with its excerpts under it when they are shown. A document-level reference
// labels each of its passages' excerpts with their page.
const FlatRow: React.FC<{
  reference: BriefReference;
  onSourceClick: SourceClick;
  excerptsOf?: ExcerptsOf;
}> = ({ reference: r, onSourceClick, excerptsOf }) => (
  <div className="brief-footnote-row">
    <a href="#" className="brief-footnote-link" onClick={clickSource(onSourceClick, r.source)}>
      <span className="citation-doc-group">
        <span className="ai-summary-citation">{r.n}</span>
      </span>
      <span className="brief-footnote-text">
        {r.title}
        {r.page ? `, p.${r.page}` : ''}
      </span>
    </a>
    {excerptsOf?.(r).map((excerpt) => (
      <ExcerptBlock
        key={excerpt.sourceId}
        excerpt={excerpt}
        label={!r.page && excerpt.page ? `p. ${excerpt.page}` : undefined}
      />
    ))}
  </div>
);

// "Title, [1] p. 32, [2] p. 56": the document once, then each of its numbers,
// exactly as the API grouped them.
const GroupedRow: React.FC<{
  group: BriefReferenceGroup;
  sourceOf: (sourceId: string) => SourceReference | null | undefined;
  onSourceClick: SourceClick;
  excerptsOfNumber?: (n: number) => ReferenceExcerpt[];
}> = ({ group: g, sourceOf, onSourceClick, excerptsOfNumber }) => (
  <div className="brief-footnote-group">
    <span className="brief-footnote-text">{g.title}</span>
    {g.cites.map((c, i) => (
      <span className="brief-footnote-cite" key={`${c.n}-${c.page}-${i}`}>
        {/* The number is shown once per run of the same citation, so a
            document cited from many pages reads "[1] p. 9, p. 11" rather
            than repeating "[1]". */}
        {(i === 0 || g.cites[i - 1].n !== c.n) && (
          <span className="citation-doc-group">
            <a
              href="#"
              className="ai-summary-citation"
              onClick={clickSource(onSourceClick, sourceOf(c.sourceId))}
            >
              {c.n}
            </a>
          </span>
        )}
        {c.page ? (
          <a
            href="#"
            className="brief-footnote-page-link"
            onClick={clickSource(onSourceClick, sourceOf(c.sourceId))}
          >
            {` p. ${c.page}`}
          </a>
        ) : null}
      </span>
    ))}
    {excerptsOfNumber && <GroupedExcerpts group={g} excerptsOfNumber={excerptsOfNumber} />}
  </div>
);

// Under a document's row: each of its citations' excerpts, labelled with the
// citation's number and page as the row lists them.
const GroupedExcerpts: React.FC<{
  group: BriefReferenceGroup;
  excerptsOfNumber: (n: number) => ReferenceExcerpt[];
}> = ({ group: g, excerptsOfNumber }) => (
  <div className="brief-footnote-group-excerpts">
    {g.cites
      .filter((c, i) => i === 0 || g.cites[i - 1].n !== c.n)
      .flatMap((c) =>
        excerptsOfNumber(c.n).map((excerpt) => (
          <ExcerptBlock
            key={`${c.n}-${excerpt.sourceId}`}
            excerpt={excerpt}
            label={
              <>
                <span className="citation-doc-group">
                  <span className="ai-summary-citation">{c.n}</span>
                </span>
                {excerpt.page ? ` p. ${excerpt.page}` : ''}
              </>
            }
          />
        )),
      )}
  </div>
);

/**
 * The compiled References list at the end of a brief, with the grouping
 * toggles. The list, its numbers and its grouping are exactly what the API
 * returned for the brief; choosing a grouping asks the API to renumber the
 * brief and the list is re-rendered from its reply.
 */
export const BriefReferences: React.FC<{
  references: BriefReference[];
  groups: BriefReferenceGroup[];
  grouping: ReferenceGrouping;
  locked?: boolean;
  onGroupingChange: (grouping: ReferenceGrouping) => void;
  onSourceClick: SourceClick;
  /** Where the Word export's links point; the choice is shown when set. */
  wordLinkTarget?: LinkTarget;
  onWordLinkTargetChange?: (value: LinkTarget) => void;
  /** Whether each citation's excerpt is shown under it. */
  excerpts: boolean;
  onExcerptsChange: (on: boolean) => void;
  /** The brief's sections: their sources hold each passage's text and the
   *  highlights its hover card shows. */
  sections: Array<{ sources?: SourceReference[] }>;
}> = ({
  references,
  groups,
  grouping,
  locked,
  onGroupingChange,
  onSourceClick,
  wordLinkTarget,
  onWordLinkTargetChange,
  excerpts,
  onExcerptsChange,
  sections,
}) => {
  const copiesById = useMemo(() => sourceCopiesById(sections), [sections]);
  if (references.length === 0) return null;
  const sourceOf = (sourceId: string) => references.find((r) => r.sourceId === sourceId)?.source;
  const excerptsOf: ExcerptsOf = (reference) => passageExcerpts(reference.passages, copiesById);
  const excerptsOfNumber = (n: number): ReferenceExcerpt[] => {
    const reference = references.find((r) => r.n === n);
    return reference ? excerptsOf(reference) : [];
  };
  return (
    <section className="brief-footnotes">
      <div className="brief-footnotes-head">
        <h2 className="brief-footnotes-title">References</h2>
        <div className="brief-footnotes-group-toggles">
          {GROUPING_OPTIONS.map((option) => (
            <label className="brief-footnotes-group-toggle" key={option}>
              <input
                disabled={locked}
                type="checkbox"
                checked={grouping === option}
                onChange={(e) => onGroupingChange(e.target.checked ? option : 'passage')}
              />
              {REFERENCE_GROUPING_LABELS[option]}
            </label>
          ))}
          <label className="brief-footnotes-group-toggle">
            <input
              type="checkbox"
              checked={excerpts}
              onChange={(e) => onExcerptsChange(e.target.checked)}
            />
            {REFERENCE_EXCERPTS_LABEL}
          </label>
        </div>
        {wordLinkTarget && onWordLinkTargetChange && (
          <WordLinkChoice value={wordLinkTarget} onChange={onWordLinkTargetChange} />
        )}
      </div>
      <div className="brief-footnotes-list">
        {grouping === 'document-multiple'
          ? groups.map((g) => (
              <GroupedRow
                key={g.docId || g.title}
                group={g}
                sourceOf={sourceOf}
                onSourceClick={onSourceClick}
                excerptsOfNumber={excerpts ? excerptsOfNumber : undefined}
              />
            ))
          : references.map((r) => (
              <FlatRow
                key={r.n}
                reference={r}
                onSourceClick={onSourceClick}
                excerptsOf={excerpts ? excerptsOf : undefined}
              />
            ))}
      </div>
    </section>
  );
};
