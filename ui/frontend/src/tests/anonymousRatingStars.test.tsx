/**
 * Rating stars on chat answers were shown only to signed-in users. With
 * `features.anonymous_ratings` on, a visitor who is not signed in sees them
 * too; with it off, or with the user module off, they stay hidden.
 */
import React from 'react';
import { render, screen } from '@testing-library/react';

const mockFlags = { USER_MODULE: true, ANONYMOUS_RATINGS: true };

vi.mock('../config', async () => {
  const actual = await vi.importActual('../config');
  return {
    __esModule: true,
    ...actual,
    get USER_MODULE() {
      return mockFlags.USER_MODULE;
    },
    get ANONYMOUS_RATINGS() {
      return mockFlags.ANONYMOUS_RATINGS;
    },
  };
});
vi.mock('react-markdown', async () => {
  const React = await vi.importActual<typeof import('react')>('react');
  return {
    __esModule: true,
    default: ({ children }: { children: React.ReactNode }) =>
      React.createElement('div', null, children),
  };
});
vi.mock('remark-gfm', () => ({ __esModule: true, default: () => {} }));
vi.mock('../components/ratings/StarRating', async () => {
  const React = await vi.importActual<typeof import('react')>('react');
  return {
    __esModule: true,
    default: () => React.createElement('span', { 'data-testid': 'rating-stars' }),
  };
});
vi.mock('../components/assistant/ToolCallPanel', () => ({
  __esModule: true,
  ToolCallPanel: () => null,
}));

import { ChatMessageComponent } from '../components/assistant/ChatMessage';
import { ChatMessage } from '../types/api';

const answer: ChatMessage = {
  id: 'msg-2',
  role: 'assistant',
  content: 'Food security refers to...',
  createdAt: new Date().toISOString(),
};

const renderAnswer = (isAuthenticated: boolean) =>
  render(
    <ChatMessageComponent
      message={answer}
      isAuthenticated={isAuthenticated}
      onRequestRatingModal={() => {}}
    />
  );

const RATING_STARS = 'rating-stars';

describe('rating stars on a chat answer', () => {
  beforeEach(() => {
    mockFlags.USER_MODULE = true;
    mockFlags.ANONYMOUS_RATINGS = true;
  });

  test('show for an anonymous visitor when anonymous ratings are on', () => {
    renderAnswer(false);
    expect(screen.getByTestId(RATING_STARS)).toBeInTheDocument();
  });

  test('stay hidden from an anonymous visitor when anonymous ratings are off', () => {
    mockFlags.ANONYMOUS_RATINGS = false;
    renderAnswer(false);
    expect(screen.queryByTestId(RATING_STARS)).not.toBeInTheDocument();
  });

  test('show for a signed-in user when anonymous ratings are off', () => {
    mockFlags.ANONYMOUS_RATINGS = false;
    renderAnswer(true);
    expect(screen.getByTestId(RATING_STARS)).toBeInTheDocument();
  });

  test('stay hidden when the user module is off', () => {
    mockFlags.USER_MODULE = false;
    renderAnswer(false);
    expect(screen.queryByTestId(RATING_STARS)).not.toBeInTheDocument();
  });
});
