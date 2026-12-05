import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import GroupSettingsManager from '../components/admin/GroupSettingsManager';

vi.mock('axios');
const mockedAxios = axios as Mocked<typeof axios>;

vi.mock('../../src/config', () => ({
  __esModule: true,
  default: '/api',
}));

const group = (search_settings: Record<string, unknown> | null) => ({
  id: 'g1',
  name: 'Analysts',
  description: '',
  is_default: true,
  created_at: '2026-01-01T00:00:00Z',
  datasource_keys: [],
  member_count: 3,
  search_settings,
});

const rule = (key: string, group: string, name: string, extra: Record<string, unknown> = {}) => ({
  key,
  group,
  name,
  whenOn: `${name} applies.`,
  whenOff: `${name} is skipped.`,
  needs: null,
  setting: null,
  ...extra,
});

const CHECKS_BY_A_SECOND_MODEL = 'Checks by a second model call';

const RULES = [
  rule('dropUncited', 'What each sentence must pass', 'Drop sentences that have no citation'),
  rule('citationCheck', CHECKS_BY_A_SECOND_MODEL, 'Check each sentence against its passage', {
    setting: 'briefCitationCheck',
  }),
  rule('scopeReview', CHECKS_BY_A_SECOND_MODEL, 'Check that each finding belongs to this section', {
    needs: 'citationCheck',
  }),
];

const serve = (settings: Record<string, unknown> | null) => {
  mockedAxios.get.mockImplementation((url: string) => {
    if (url.endsWith('/groups/brief-rules')) return Promise.resolve({ data: RULES });
    if (url.endsWith('/groups/brief-defaults')) {
      return Promise.resolve({ data: { sectionPrompt: 'Write a section.', citationCheck: true } });
    }
    return Promise.resolve({ data: [group(settings)] });
  });
  mockedAxios.patch.mockResolvedValue({ data: group(settings) });
};

const openBriefTab = async () => {
  fireEvent.click(await screen.findByRole('tab', { name: 'Brief' }));
  await screen.findByText('Writing rules');
};

describe('Group Settings > Brief > Writing rules', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/admin');
    vi.clearAllMocks();
  });

  test('shows every rule on until a group switches one off', async () => {
    serve({ briefRules: { dropUncited: false } });
    render(<GroupSettingsManager />);
    await openBriefTab();
    expect(screen.getByText('How a Brief section is written')).toBeInTheDocument();
    expect(screen.getByText(/The writer is the language model chosen for Brief/)).toBeInTheDocument();
    expect(screen.getByText('2 of 3 rules are on')).toBeInTheDocument();
    expect(screen.getByLabelText('Drop sentences that have no citation')).not.toBeChecked();
    expect(screen.getByText('Off: Drop sentences that have no citation is skipped.')).toBeInTheDocument();
    expect(screen.getByLabelText('Check each sentence against its passage')).toBeChecked();
    const checks = screen.getByRole('group', { name: CHECKS_BY_A_SECOND_MODEL });
    expect(within(checks).getAllByRole('checkbox')).toHaveLength(2);
  });

  test('Deactivate all turns every rule off, the citation check included, and saves them', async () => {
    serve(null);
    render(<GroupSettingsManager />);
    await openBriefTab();
    fireEvent.click(screen.getByRole('button', { name: 'Deactivate all' }));
    expect(screen.getByText('0 of 3 rules are on')).toBeInTheDocument();
    expect(screen.getByText(/only runs while "Check each sentence against its passage" is on/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Save Settings'));
    await waitFor(() => expect(mockedAxios.patch).toHaveBeenCalled());
    const body = mockedAxios.patch.mock.calls[0][1] as { search_settings: Record<string, unknown> };
    expect(body.search_settings.briefCitationCheck).toBe(false);
    expect(body.search_settings.briefRules).toEqual({ dropUncited: false, scopeReview: false });
  });

  test('Activate all turns them back on and one rule can then be switched off', async () => {
    serve({ briefCitationCheck: false, briefRules: { dropUncited: false, scopeReview: false } });
    render(<GroupSettingsManager />);
    await openBriefTab();
    expect(screen.getByText('0 of 3 rules are on')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Activate all' }));
    expect(screen.getByText('3 of 3 rules are on')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Activate all' })).toBeDisabled();
    fireEvent.click(screen.getByLabelText('Check that each finding belongs to this section'));
    expect(screen.getByText('2 of 3 rules are on')).toBeInTheDocument();
  });
});
