// Translations of citation cards, kept by the block of cited content that
// owns the cards. A card's own state would not do: highlight enrichment
// re-creates the citation badges, which would drop a translation mid-request.

import React, { useCallback, useMemo, useRef, useState } from 'react';
import { SourceReference } from '../../types/api';
import {
  TranslatableParts,
  translateParts,
  translationErrorMessage,
} from '../../utils/translation';

/**
 * What the language dropdown shows before anything is translated. A citation
 * source does not carry its document's language, so, as on a Search result
 * without one, the first entry stands for the original text.
 */
export const ORIGINAL_LANGUAGE = 'en';

export interface CitationTranslation {
  /** The language chosen; absent while the original is shown. */
  language?: string;
  isTranslating: boolean;
  title?: string;
  /** The translated section path. */
  section?: string;
  body?: string;
  /** Why the last translation failed, ready to show. */
  error?: string;
}

export interface CitationTranslations {
  byKey: ReadonlyMap<string, CitationTranslation>;
  /** Translate the card `key` into `newLang`, or restore its original. */
  changeLanguage: (key: string, parts: TranslatableParts, newLang: string) => Promise<void>;
}

export const useCitationTranslations = (): CitationTranslations => {
  const [byKey, setByKey] = useState<ReadonlyMap<string, CitationTranslation>>(new Map());
  // The newest request per card: an answer to an older one is dropped, so a
  // slow translation cannot replace the language chosen after it.
  const latest = useRef(new Map<string, number>());

  const changeLanguage = useCallback(
    async (key: string, parts: TranslatableParts, newLang: string) => {
      const ticket = (latest.current.get(key) ?? 0) + 1;
      latest.current.set(key, ticket);
      const isStale = () => latest.current.get(key) !== ticket;
      const set = (value: CitationTranslation) =>
        setByKey((prev) => new Map(prev).set(key, value));

      if (newLang === ORIGINAL_LANGUAGE) {
        set({ isTranslating: false });
        return;
      }
      set({ language: newLang, isTranslating: true });
      try {
        // No source language: the translation provider detects it.
        const translated = await translateParts(parts, newLang);
        if (isStale()) return;
        set({
          language: newLang,
          isTranslating: false,
          title: translated.title,
          section: translated.headings,
          body: translated.text,
        });
      } catch (error) {
        if (isStale()) return;
        console.error('Citation translation error', error);
        set({ isTranslating: false, error: translationErrorMessage(error) });
      }
    },
    [],
  );

  return useMemo(() => ({ byKey, changeLanguage }), [byKey, changeLanguage]);
};

export const CitationTranslationContext = React.createContext<CitationTranslations | null>(null);

/**
 * The translation of one card, and how to change it. `changeLanguage` is
 * absent without a source or outside a block that keeps translations.
 */
export const useCardTranslation = (
  num: number,
  source: SourceReference | undefined,
  section: string | null,
  body: string,
): { translation?: CitationTranslation; changeLanguage?: (newLang: string) => void } => {
  const translations = React.useContext(CitationTranslationContext);
  if (!source || !translations) return {};
  const key = source.chunkId || `${source.docId}:${source.page ?? ''}:${num}`;
  const parts = { title: source.title || '', text: body, headings: section ? [section] : [] };
  return {
    translation: translations.byKey.get(key),
    changeLanguage: (newLang) => void translations.changeLanguage(key, parts, newLang),
  };
};
