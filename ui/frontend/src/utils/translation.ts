import API_BASE_URL from '../config';
import { jsonRequestHeaders } from './requestHeaders';

/** Shown when the API gives no message of its own (for example, no network). */
export const TRANSLATION_FAILED_MESSAGE = 'Translation failed. Please try again.';

/** A translation the API could not deliver. `message` is ready to show. */
export class TranslationRequestError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'TranslationRequestError';
  }
}

const errorMessageFrom = async (resp: Response): Promise<string> => {
  try {
    const body = await resp.json();
    if (body && typeof body.detail === 'string' && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    // The body was not JSON, so the API sent no message to show.
  }
  return TRANSLATION_FAILED_MESSAGE;
};

/**
 * Ask the API to translate `text` into `targetLanguage`.
 *
 * Resolves with the translation. Rejects with a TranslationRequestError
 * whose message is the API's own (for example "Translation failed. Please
 * try again."), so callers show it instead of the untranslated text.
 */
export const requestTranslation = async (
  text: string,
  targetLanguage: string,
  sourceLanguage?: string
): Promise<string> => {
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE_URL}/translate`, {
      method: 'POST',
      credentials: 'include',
      headers: jsonRequestHeaders(),
      body: JSON.stringify({
        text,
        target_language: targetLanguage,
        source_language: sourceLanguage,
      }),
    });
  } catch (err) {
    console.error('Translation request failed', err);
    throw new TranslationRequestError(TRANSLATION_FAILED_MESSAGE);
  }
  if (!resp.ok) {
    throw new TranslationRequestError(await errorMessageFrom(resp));
  }
  const data = await resp.json();
  return data.translated_text;
};

/** The message to show for an error thrown while translating. */
export const translationErrorMessage = (error: unknown): string =>
  error instanceof TranslationRequestError ? error.message : TRANSLATION_FAILED_MESSAGE;

/** The parts of one excerpt that are translated together. */
export interface TranslatableParts {
  title: string;
  text: string;
  /** The section path, outermost heading first. */
  headings: string[];
}

/** `headings` is the translated section path joined with " > ". */
export interface TranslatedParts {
  title: string;
  text: string;
  headings?: string;
}

/** Translate a section path as one " > " line; nothing to do without headings. */
export const translateHeadings = async (
  headings: string[],
  targetLanguage: string,
  sourceLanguage?: string
): Promise<string | undefined> => {
  if (!headings.length) {
    return undefined;
  }
  return requestTranslation(headings.join(' > '), targetLanguage, sourceLanguage);
};

/**
 * Translate an excerpt's title, text and section path. Search result cards
 * and citation cards both translate through this, so they show the same
 * parts in the chosen language. Rejects if any part fails.
 */
export const translateParts = async (
  parts: TranslatableParts,
  targetLanguage: string,
  sourceLanguage?: string
): Promise<TranslatedParts> => {
  const [title, text, headings] = await Promise.all([
    requestTranslation(parts.title, targetLanguage, sourceLanguage),
    requestTranslation(parts.text, targetLanguage, sourceLanguage),
    translateHeadings(parts.headings, targetLanguage, sourceLanguage),
  ]);
  return { title, text, headings };
};
