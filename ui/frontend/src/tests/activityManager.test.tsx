import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios from 'axios';

vi.mock('../config', () => ({ __esModule: true, default: '/api' }));
vi.mock('axios');
const mockedAxios = axios as Mocked<typeof axios>;

import ActivityManager from '../components/admin/ActivityManager';

const searchRow = {
  id: 'row-1',
  user_id: 'user-1',
  user_email: 'reader@example.org',
  user_display_name: 'Reader',
  search_id: 'search-1',
  query: 'school meals',
  filters: null,
  search_results: null,
  ai_summary: null,
  url: null,
  has_ratings: false,
  created_at: '2026-11-30T10:00:00Z',
  llm_model: null,
  prompt_tokens: null,
  completion_tokens: null,
  cost_usd: null,
};

describe('ActivityManager', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedAxios.get.mockResolvedValue({
      data: { items: [searchRow], total: 1, page: 1, page_size: 50 },
    });
  });

  // Highlighting is not logged as activity: the API keeps only a running
  // usage total for it, which this page never receives.
  test('the Type filter offers what people did, and not highlighting', async () => {
    render(<ActivityManager />);
    await waitFor(() => expect(screen.getByText('school meals')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Filter type' }));

    const offered = within(screen.getByText('Filter type').closest('.filter-popover') as HTMLElement);
    expect(offered.getByText('search')).toBeInTheDocument();
    expect(offered.getByText('brief')).toBeInTheDocument();
    expect(offered.queryByText('highlight')).not.toBeInTheDocument();
  });
});
