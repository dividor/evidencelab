import React from 'react';

/**
 * The reason a translation failed, shown where the translation was asked
 * for. Renders nothing when there is no error.
 */
export const TranslationErrorNotice = ({ message }: { message?: string | null }) =>
  message ? (
    <p className="translation-error" role="alert">
      {message}
    </p>
  ) : null;
