// The card that opens over a citation badge: the cited document, its page and
// language dropdown, and the passage that supports the claim. Where the card
// goes and when it opens or closes is decided by useCitationCard.

import React, { useEffect, useRef, useState } from 'react';
import { SourceReference } from '../../types/api';
import { LanguageSelector } from '../LanguageSelector';
import { TranslationErrorNotice } from '../TranslationErrorNotice';
import { CitationExcerpt } from './CitationExcerpt';
import { CardPosition } from './useCitationCard';
import { CitationTranslation, ORIGINAL_LANGUAGE } from './useCitationTranslations';

type Matches = React.ComponentProps<typeof CitationExcerpt>['matches'];

interface CardText {
  title: string;
  section: string | null;
  body: string;
  matches?: Matches;
}

/** The card's text in the language chosen, or the original. */
const textToShow = (original: CardText, translation?: CitationTranslation): CardText => {
  if (translation?.body === undefined) return original;
  return {
    title: translation.title || original.title,
    section: original.section && (translation.section || original.section),
    body: translation.body,
    // The highlighted spans were found in the original text, so a translation
    // is shown without them.
    matches: undefined,
  };
};

const CardMeta: React.FC<{
  page?: number;
  translation?: CitationTranslation;
  onLanguageChange?: (newLang: string) => void;
  onPickerOpen: () => void;
}> = ({ page, translation, onLanguageChange, onPickerOpen }) => (
  <div className="citation-hover-meta-row">
    {typeof page === 'number' && <div className="citation-hover-meta">Page {page}</div>}
    {onLanguageChange && (
      <LanguageSelector
        value={translation?.language || ORIGINAL_LANGUAGE}
        isTranslating={Boolean(translation?.isTranslating)}
        translatingLang={translation?.language}
        onChange={onLanguageChange}
        onOpen={onPickerOpen}
        style={{ marginLeft: 'auto', flexShrink: 0 }}
      />
    )}
  </div>
);

const CardPassage: React.FC<{
  text: CardText;
  claim?: string;
  highlighting: boolean;
}> = ({ text, claim, highlighting }) => {
  // The excerpt is clipped until the reader asks for the rest; expanding turns
  // the body into a scroll area (with its scrollbar) rather than a long card.
  const [expanded, setExpanded] = useState(false);
  const [clipped, setClipped] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);

  // Is there more text than the collapsed height shows? Measured after the
  // card renders, so "Show more" only appears when it would do something.
  useEffect(() => {
    const el = bodyRef.current;
    if (el) setClipped(el.scrollHeight > el.clientHeight + 4);
  }, [text.body, expanded]);

  return (
    <>
      <div
        ref={bodyRef}
        className={`citation-hover-excerpt${expanded ? ' citation-hover-excerpt-open' : ''}`}
      >
        {text.section && <div className="citation-hover-section">{text.section}</div>}
        {highlighting && (
          <div className="citation-hover-pending">
            <span className="brief-spinner citation-hover-spinner" />
            Highlighting relevant text …
          </div>
        )}
        <CitationExcerpt text={text.body} claim={claim} matches={text.matches} />
      </div>
      {(clipped || expanded) && (
        <button
          type="button"
          className="citation-hover-more"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
    </>
  );
};

export const CitationHoverCard: React.FC<{
  cardRef: React.Ref<HTMLDivElement>;
  position: CardPosition;
  num: number;
  source: SourceReference;
  section: string | null;
  body: string;
  matches?: Matches;
  claim?: string;
  // A highlight pass for this claim is running.
  highlighting: boolean;
  translation?: CitationTranslation;
  // Absent where the card cannot be translated; no dropdown is shown then.
  onLanguageChange?: (newLang: string) => void;
  onPickerOpen: () => void;
  onMouseEnter: () => void;
  onMouseMove: (event: React.MouseEvent) => void;
  onMouseLeave: () => void;
}> = ({
  cardRef,
  position,
  num,
  source,
  section,
  body,
  matches,
  claim,
  highlighting,
  translation,
  onLanguageChange,
  onPickerOpen,
  ...pointerHandlers
}) => {
  const text = textToShow(
    { title: source.title || `Source ${num}`, section, body, matches },
    translation,
  );
  const translated = translation?.body !== undefined;
  return (
    <div ref={cardRef} className="citation-hover-card" style={position} {...pointerHandlers}>
      <div className="citation-hover-title">{text.title}</div>
      <CardMeta
        page={source.page}
        translation={translation}
        onLanguageChange={source.text ? onLanguageChange : undefined}
        onPickerOpen={onPickerOpen}
      />
      <TranslationErrorNotice message={translation?.error} />
      {source.text && (
        <CardPassage
          text={text}
          claim={claim}
          highlighting={highlighting && !translated && !matches?.length}
        />
      )}
    </div>
  );
};
