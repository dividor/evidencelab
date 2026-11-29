import { WanderingSpinner } from '../WanderingSpinner';
import React, { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { escapeRegExp } from '../../utils/textHighlighting';
import './claimAssessment.css';
import type { SectionRunDetail } from './briefTypes';

function citedClaims(content: string, number: number): string[] {
  // Some writers put citation markers after the period. Keep them with the claim.
  const sentences = content.replace(/\*\*|__/g, '').replace(/([.!?])\s*((?:\[\??[\d, ]+\])+)/g, '$2$1')
    .split(/\n+|(?<=[.!?])\s+/);
  return Array.from(new Set(sentences.filter(text => text.includes(`[?${number}]`))
    .map(text => text.trim().replace(/^(?:[-*+]|\d+[.)])\s+/, '').replace(/\[\??[\d, ]+\]/g, '')
      .replace(/\s+([.!?,])/g, '$1').trim()).filter(Boolean)));
}

function OriginalResults({ detail }: { detail: SectionRunDetail }) {
  const [query, setQuery] = useState('');
  const needle = query.trim();
  const pattern = needle ? new RegExp(`(${escapeRegExp(needle)})`, 'iu') : null;
  const matches = (value: string | number | undefined) =>
    value != null && !!pattern?.test(String(value));
  const highlight = (value: string | number) => pattern
    ? String(value).split(pattern).map((part, i) => i % 2 === 1
      ? <mark key={i} className="brief-fact-quote">{part}</mark> : part)
    : value;
  const results = detail.sources.filter(source => !pattern ||
    [source.title, source.text, source.index, detail.displayNumbers[String(source.index)], ...(source.headings ?? [])]
      .some(matches));
  return <>
    <label className="missing-citation-search">
      <span>Search original results</span>
      <input type="search" value={query} placeholder="Title, passage or citation number"
        onChange={event => setQuery(event.target.value)} />
    </label>
    <p className="missing-citation-count" role="status">{results.length} of {detail.sources.length} results</p>
    {detail.sourcesRetained === 'cited-without-excerpt' && <p>This older run kept only cited source records, without excerpts.</p>}
    {results.map((source, i) => (
      <article className="brief-claim-source missing-citation-result" key={`${source.index}-${source.chunkId}-${i}`}>
        <h4>{highlight(source.title || 'Untitled source')}{source.page != null && ` · p. ${source.page}`}</h4>
        <p className="missing-citation-numbers">Original: {highlight(source.index ?? 'Unnumbered')} · Final: {highlight(detail.displayNumbers[String(source.index)] ?? 'Unassigned')}</p>
        {source.headings?.some(matches) && <p>{highlight(source.headings.join(' › '))}</p>}
        {source.text && <details key={needle} open={!!pattern}>
          <summary>Read passage</summary>
          <div className="brief-fact-excerpt">{highlight(source.text)}</div>
        </details>}
      </article>
    ))}
    {results.length === 0 && <p>{needle ? 'No saved result matches your search.' : 'No source results were saved for this run.'}</p>}
  </>;
}

export function MissingCitationDialog({ number, content, detail, loadFailed, onClose }: {
  number: number; content: string; detail: SectionRunDetail | null; loadFailed: boolean; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  const claims = citedClaims(content, number);
  return createPortal(<dialog ref={dialog} aria-label={`Citation ${number}`}
    className="brief-modal brief-claim-dialog missing-citation-dialog" onCancel={onClose}>
    <button type="button" className="brief-modal-close brief-claim-close" onClick={onClose} aria-label="Close">×</button>
    <h2>Citation {number}</h2>
    <h3>{claims.length > 1 ? 'Claims' : 'Claim'}</h3>
    {claims.map(claim => <blockquote key={claim} className="claim-verbatim"><q>{claim}</q></blockquote>)}
    {!claims.length && <p>This citation has no claim in the current text.</p>}
    <h3>Source results</h3>
    {loadFailed ? <p role="alert">The original results are unavailable.</p> :
      detail ? <OriginalResults detail={detail} /> : <WanderingSpinner label="Loading original results" compact />}
  </dialog>, document.body);
}
