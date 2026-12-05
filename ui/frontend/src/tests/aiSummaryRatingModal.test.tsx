import React from 'react';
import { render } from '@testing-library/react';

import { AiSummaryRatingModal } from '../components/app/SearchTabContent';
import type { Rating } from '../hooks/useRatings';

// Capture what AiSummaryRatingModal hands to the shared RatingModal.
let mockRatingModalProps: Record<string, any> | null = null;
vi.mock('../components/ratings/RatingModal', () => ({
  __esModule: true,
  default: (props: Record<string, any>) => {
    mockRatingModalProps = props;
    return <div data-testid="rating-modal" />;
  },
}));

const RATING: Rating = {
  id: 'r-1',
  user_id: 'u-1',
  rating_type: 'ai_summary',
  reference_id: 'search-1',
  item_id: null,
  score: 4,
  comment: 'Useful summary',
  context: null,
  url: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const renderModal = (props: Partial<React.ComponentProps<typeof AiSummaryRatingModal>> = {}) =>
  render(
    <AiSummaryRatingModal
      isOpen
      initialScore={3}
      onClose={vi.fn()}
      onSubmit={vi.fn()}
      onDelete={vi.fn()}
      {...props}
    />,
  );

describe('AiSummaryRatingModal', () => {
  beforeEach(() => {
    mockRatingModalProps = null;
  });

  test('shows nothing while closed', () => {
    const { queryByTestId } = renderModal({ isOpen: false, rating: RATING });

    expect(queryByTestId('rating-modal')).toBeNull();
    expect(mockRatingModalProps).toBeNull();
  });

  test('opens the rating dialog with the earlier comment and passes the handlers through', () => {
    const onClose = vi.fn();
    const onSubmit = vi.fn();
    renderModal({ rating: RATING, onClose, onSubmit });

    expect(mockRatingModalProps).toMatchObject({
      isOpen: true,
      title: 'Rate this AI summary',
      initialScore: 3,
      initialComment: 'Useful summary',
      onClose,
      onSubmit,
    });
  });

  test('deleting removes the earlier rating by its id', () => {
    const onDelete = vi.fn();
    renderModal({ rating: RATING, onDelete });

    mockRatingModalProps!.onDelete();
    expect(onDelete).toHaveBeenCalledWith('r-1');
  });

  test('with no earlier rating there is no comment and nothing to delete', () => {
    renderModal();

    expect(mockRatingModalProps!.initialComment).toBe('');
    expect(mockRatingModalProps!.onDelete).toBeUndefined();
  });

  test('an earlier rating without a comment starts with an empty one', () => {
    renderModal({ rating: { ...RATING, comment: null } });

    expect(mockRatingModalProps!.initialComment).toBe('');
  });
});
