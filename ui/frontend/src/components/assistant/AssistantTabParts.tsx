import React from 'react';

/** Parts of the Research Assistant tab (AssistantTab.tsx). */

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** The welcome shown before the first message, with example questions to try. */
export const AssistantWelcome: React.FC<{
  exampleQueries?: string[];
  modelsReady: boolean;
  onExample: (query: string) => void;
}> = ({ exampleQueries, modelsReady, onExample }) => {
  const hasExamples = exampleQueries && exampleQueries.length > 0;
  return (
    <div className="assistant-welcome">
      <div className="assistant-welcome-icon">
        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="var(--brand-primary)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          <path d="M8 9h8M8 13h6" />
        </svg>
      </div>
      <h2>Research Assistant</h2>
      <p>
        Ask questions about the documents in this collection.
        The assistant will search, analyze, and synthesize findings with citations.
      </p>
      {hasExamples && (
        <div className="assistant-welcome-examples">
          <span className="assistant-examples-label">Try:</span>
          {exampleQueries.map((q) => (
            <button
              key={q}
              className="assistant-example-btn"
              disabled={!modelsReady}
              onClick={() => onExample(q)}
            >
              {capitalize(q)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

/**
 * The links beside the chat input: the deep research toggle, and for a
 * signed-in user the chat history and, once there are messages, New chat.
 */
export const ChatFooterLinks: React.FC<{
  isAuthenticated: boolean;
  deepResearchToggle: React.ReactNode;
  hasMessages: boolean;
  onToggleHistory: () => void;
  onNewChat: () => void;
}> = ({ isAuthenticated, deepResearchToggle, hasMessages, onToggleHistory, onNewChat }) => {
  if (!isAuthenticated) {
    return (
      <span className="chat-footer-links">
        {deepResearchToggle}
      </span>
    );
  }
  return (
    <span className="chat-footer-links">
      {deepResearchToggle}
      <button
        className="chat-history-toggle"
        onClick={onToggleHistory}
      >
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="10" />
          <polyline points="12 6 12 12 16 14" />
        </svg>
        Chat history
      </button>
      {hasMessages && (
        <button className="chat-history-toggle" onClick={onNewChat}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 5v14M5 12h14" />
          </svg>
          New chat
        </button>
      )}
    </span>
  );
};
