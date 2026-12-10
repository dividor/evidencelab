import React from 'react';
import { LANGUAGES } from '../constants';
import { RainbowText } from './RainbowText';

/**
 * The language dropdown that translates one piece of content: a Search
 * result, the AI summary, or a citation card. While a translation is running
 * the dropdown is covered by the animated name of the language being fetched.
 */
export const LanguageSelector = ({
  value,
  isTranslating,
  translatingLang,
  onChange,
  onOpen,
  overlayBackground = 'white',
  style,
}: {
  /** The language shown as selected (ISO code). */
  value: string;
  isTranslating: boolean;
  /** The language being fetched, named on the overlay while translating. */
  translatingLang?: string | null;
  onChange: (newLang: string) => void;
  /** The reader is about to open the list (pointer or keyboard). */
  onOpen?: () => void;
  /** Matches the surface the selector sits on, so the overlay hides it. */
  overlayBackground?: string;
  style?: React.CSSProperties;
}) => (
  <div
    className="result-language-selector"
    onClick={(e) => e.stopPropagation()}
    style={{ position: 'relative', display: 'inline-block', ...style }}
  >
    {isTranslating && (
      <div
        className="rainbow-overlay translating-dropdown"
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          width: '100%',
          height: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: overlayBackground,
          pointerEvents: 'none',
          fontSize: '0.8rem',
          borderRadius: '4px',
          zIndex: 1
        }}
      >
        <RainbowText text={LANGUAGES[translatingLang || 'en'] || '...'} />
      </div>
    )}
    <select
      aria-label="Language"
      value={value}
      onChange={(e: React.ChangeEvent<HTMLSelectElement>) => onChange(e.target.value)}
      onPointerDown={onOpen}
      onKeyDown={onOpen}
      style={{
        fontSize: '0.8rem',
        padding: '2px 4px',
        border: 'none',
        borderRadius: '4px',
        backgroundColor: 'transparent',
        color: '#6b7280',
        cursor: 'pointer',
        visibility: isTranslating ? 'hidden' : 'visible'
      }}
    >
      {Object.entries(LANGUAGES).map(([code, name]) => (
        <option key={code} value={code}>
          {name}
        </option>
      ))}
    </select>
  </div>
);
