// The excerpts shown under each reference when "Include excerpt with
// reference" is ticked, on screen and in the Word export. The API lists the
// passages each reference's number covers (`BriefReference.passages`); their
// text and highlights come from the brief's section sources, the same records
// the citation hover cards read, so the list shows what a hover card shows.

import { SourceReference } from '../../types/api';
import type { ReferenceExcerpt } from '../../utils/exportResultsToDocx';
import { parseSectionBreadcrumb } from '../citations/CitedContent';
import { BriefPassage, BriefReference } from './briefTypes';

type Span = ReferenceExcerpt['matches'][number];

/** Every copy of each brief source in the sections, by source id: each
 *  section's display sources, and the passages riding along under a
 *  document's number as their variants. A source cited in two sections has a
 *  copy in each, with that section's highlights. */
export const sourceCopiesById = (
  sections: Array<{ sources?: SourceReference[] }>,
): Map<string, SourceReference[]> => {
  const out = new Map<string, SourceReference[]>();
  const add = (source: SourceReference): void => {
    if (!source.sourceId) return;
    const copies = out.get(source.sourceId);
    if (copies) copies.push(source);
    else out.set(source.sourceId, [source]);
  };
  sections.forEach((section) =>
    (section.sources || []).forEach((source) => {
      add(source);
      (source.variants || []).forEach(add);
    }),
  );
  return out;
};

/** The spans to highlight in a passage under its reference: every span its
 *  hover cards highlight, for each sentence that cites it, each once. A
 *  passage with no per-sentence highlights shows its search highlights, as
 *  its hover card does. */
export const passageMatches = (copies: SourceReference[]): Span[] => {
  const seen = new Set<string>();
  const spans = copies
    .flatMap((copy) => (copy.claimMatches || []).flatMap((entry) => entry.matches))
    .filter((span) => {
      const key = span.matchedText || `${span.start}-${span.end}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  if (spans.length) return spans;
  return copies.find((copy) => copy.semanticMatches?.length)?.semanticMatches ?? [];
};

/** The excerpts of the passages a reference covers, in the API's order. A
 *  passage whose section is being rewritten is not in the live sections until
 *  the API's reply arrives; it is left out until then. */
export const passageExcerpts = (
  passages: BriefPassage[],
  copiesById: Map<string, SourceReference[]>,
): ReferenceExcerpt[] =>
  passages.flatMap((passage) => {
    const copies = copiesById.get(passage.sourceId);
    const text = copies?.find((copy) => copy.text)?.text;
    if (!copies || !text) return [];
    const { section, body } = parseSectionBreadcrumb(text);
    return [
      {
        sourceId: passage.sourceId,
        page: passage.page ?? null,
        section,
        text: body,
        matches: passageMatches(copies),
      },
    ];
  });

/** Each reference's excerpts, in reference order (for the Word export). */
export const referenceExcerptsOf = (
  references: BriefReference[],
  sections: Array<{ sources?: SourceReference[] }>,
): ReferenceExcerpt[][] => {
  const copiesById = sourceCopiesById(sections);
  return references.map((reference) => passageExcerpts(reference.passages, copiesById));
};
