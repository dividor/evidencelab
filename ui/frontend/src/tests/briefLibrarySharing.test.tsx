import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { BriefCentral } from '../components/brief/BriefCentral';
import { LibraryShareModal } from '../components/brief/BriefShareDialog';
import { BriefListItem, BriefTemplate, VoiceProfile } from '../components/brief/briefTypes';
import { CentralTab, UseBriefCentralReturn } from '../components/brief/useBriefCentral';

vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  API_KEY: undefined,
  USER_MODULE: true,
}));

const mockListShares = vi.fn();
const mockAddShare = vi.fn();
const mockRemoveShare = vi.fn();
const mockSearch = vi.fn();
vi.mock('../components/brief/briefCentralApi', () => ({
  __esModule: true,
  listLibraryShares: (...args: unknown[]) => mockListShares(...args),
  addLibraryShare: (...args: unknown[]) => mockAddShare(...args),
  removeLibraryShare: (...args: unknown[]) => mockRemoveShare(...args),
  searchShareTargets: (...args: unknown[]) => mockSearch(...args),
  recordTemplateUse: vi.fn(async () => ({})),
  getBrief: vi.fn(),
  addBriefShare: vi.fn(),
  removeBriefShare: vi.fn(),
}));

const NOW = '2026-09-29T10:00:00Z';
const PRIYA_RAMAN = 'Priya Raman';
const SEARCH_PEOPLE_OR_GROUPS = 'Search people or groups';
const MY_TEMPLATE = 'My template';
const USE_TEMPLATE = 'Use Template';
const OPEN_BRIEF = 'Open Brief';

const PRIYA = { id: 's-1', name: PRIYA_RAMAN, kind: 'priya@example.org', is_group: false };
const TEAM = { id: 's-2', name: 'OEV team', kind: 'Group · 4 members', is_group: true };

const template = (id: string, name: string, extra: Partial<BriefTemplate> = {}): BriefTemplate => ({
  id,
  name,
  description: null,
  headings: [{ title: 'Findings', sub: false, prompt: 'Lead with outcomes' }],
  with_text: false,
  prompt: null,
  voice_profile_id: null,
  target_words: null,
  use_count: 0,
  owner_name: null,
  can_edit: true,
  share_count: 0,
  created_at: NOW,
  updated_at: NOW,
  ...extra,
});

const voice = (id: string, name: string, extra: Partial<VoiceProfile> = {}): VoiceProfile => ({
  id,
  name,
  description: null,
  instructions: 'Plain English.',
  owner_name: null,
  can_edit: true,
  share_count: 0,
  created_at: NOW,
  updated_at: NOW,
  ...extra,
});

beforeEach(() => {
  mockListShares.mockResolvedValue([PRIYA]);
  mockAddShare.mockResolvedValue([PRIYA, TEAM]);
  mockRemoveShare.mockResolvedValue(undefined);
  mockSearch.mockResolvedValue({ users: [], groups: [] });
});

describe('sharing a template or voice', () => {
  test('lists, adds and removes people and groups, reporting the new count', async () => {
    const onChanged = vi.fn();
    render(
      <LibraryShareModal kind="template" itemId="t-1" itemName="Board memo" onChanged={onChanged} onClose={vi.fn()} />,
    );

    expect(await screen.findByText(PRIYA_RAMAN)).toBeInTheDocument();
    expect(mockListShares).toHaveBeenCalledWith('template', 't-1');
    expect(screen.getByText('Share “Board memo”')).toBeInTheDocument();
    expect(screen.getByText('Can use')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS), { target: { value: 'OEV team' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('OEV team')).toBeInTheDocument();
    expect(mockAddShare).toHaveBeenCalledWith('template', 't-1', 'OEV team');
    expect(onChanged).toHaveBeenLastCalledWith(2);

    fireEvent.click(screen.getByRole('button', { name: 'Remove access for Priya Raman' }));
    await waitFor(() => expect(screen.queryByText(PRIYA_RAMAN)).toBeNull());
    expect(mockRemoveShare).toHaveBeenCalledWith('template', 't-1', 's-1');
    expect(onChanged).toHaveBeenLastCalledWith(1);
  });

  test('a voice profile shares through its own endpoints', async () => {
    render(<LibraryShareModal kind="voice" itemId="v-1" itemName="Donor memo" onClose={vi.fn()} />);
    await screen.findByText(PRIYA_RAMAN);
    expect(mockListShares).toHaveBeenCalledWith('voice', 'v-1');
    expect(screen.getByText(/write with this voice & tone profile/)).toBeInTheDocument();
  });

  test('picking a group from the suggestions shares with it straight away', async () => {
    mockSearch.mockResolvedValue({
      users: [{ email: 'oev.lead@example.org', name: 'OEV Lead' }],
      groups: [{ name: 'OEV' }, { name: 'OEV_test' }],
    });
    const onChanged = vi.fn();
    render(
      <LibraryShareModal kind="template" itemId="t-1" itemName="Board memo" onChanged={onChanged} onClose={vi.fn()} />,
    );
    await screen.findByText(PRIYA_RAMAN);
    fireEvent.change(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS), { target: { value: 'OEV' } });

    const group = await screen.findByRole('option', { name: /OEV_test.*Group/ });
    fireEvent.click(group);

    await waitFor(() => expect(mockAddShare).toHaveBeenCalledWith('template', 't-1', 'OEV_test'));
    expect(mockSearch).toHaveBeenCalledWith('OEV');
    expect(await screen.findByText('OEV team')).toBeInTheDocument();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS)).toHaveValue('');
    expect(onChanged).toHaveBeenLastCalledWith(2);
  });

  test('arrow keys pick a suggestion and Enter shares with it', async () => {
    mockSearch.mockResolvedValue({ users: [], groups: [{ name: 'OEV' }, { name: 'OEV_test' }] });
    render(<LibraryShareModal kind="voice" itemId="v-1" itemName="Donor memo" onClose={vi.fn()} />);
    await screen.findByText(PRIYA_RAMAN);
    const box = screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS);
    fireEvent.change(box, { target: { value: 'OE' } });
    await screen.findByRole('option', { name: /OEV_test/ });

    fireEvent.keyDown(box, { key: 'ArrowDown' });
    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(screen.getByRole('option', { name: /OEV_test/ })).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(box, { key: 'Enter' });

    await waitFor(() => expect(mockAddShare).toHaveBeenCalledWith('voice', 'v-1', 'OEV_test'));
  });

  test('Enter with nothing picked shares with what was typed', async () => {
    render(<LibraryShareModal kind="voice" itemId="v-1" itemName="Donor memo" onClose={vi.fn()} />);
    await screen.findByText(PRIYA_RAMAN);
    const box = screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS);
    fireEvent.change(box, { target: { value: 'someone@example.org' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(mockAddShare).toHaveBeenCalledWith('voice', 'v-1', 'someone@example.org'));
  });

  test('an error from the server is shown, not swallowed', async () => {
    mockAddShare.mockRejectedValue(new Error('No user with that email address'));
    render(<LibraryShareModal kind="voice" itemId="v-1" itemName="Donor memo" onClose={vi.fn()} />);
    await screen.findByText(PRIYA_RAMAN);
    fireEvent.change(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS), { target: { value: 'x@y.z' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('No user with that email address')).toBeInTheDocument();
    expect(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS)).toHaveValue('x@y.z');
  });
});

const fakeCentral = (tab: CentralTab, overrides: Partial<UseBriefCentralReturn> = {}): UseBriefCentralReturn =>
  ({
    tab,
    setTab: vi.fn(),
    myBriefs: [],
    sharedBriefs: [],
    templates: [
      template('t-mine', MY_TEMPLATE, { share_count: 2 }),
      template('t-theirs', 'Their template', { can_edit: false, owner_name: 'Priya' }),
    ],
    voices: [
      voice('v-mine', 'My voice'),
      voice('v-theirs', 'Their voice', { can_edit: false, owner_name: 'Priya' }),
    ],
    loading: false,
    error: null,
    setError: vi.fn(),
    refresh: vi.fn(),
    removeBrief: vi.fn().mockResolvedValue(undefined),
    saveTemplate: vi.fn(),
    copyTemplate: vi.fn().mockResolvedValue(template('t-copy', 'Copy of Their template')),
    removeTemplate: vi.fn().mockResolvedValue(undefined),
    setTemplateShareCount: vi.fn(),
    saveVoice: vi.fn(),
    copyVoice: vi.fn().mockResolvedValue(voice('v-copy', 'Copy of Their voice')),
    removeVoice: vi.fn().mockResolvedValue(undefined),
    setVoiceShareCount: vi.fn(),
    refreshVoices: vi.fn().mockResolvedValue(undefined),
    voiceById: () => null,
    ...overrides,
  }) as unknown as UseBriefCentralReturn;

const card = (title: string): HTMLElement =>
  screen.getByText(title).closest('.bc-card') as HTMLElement;

describe('Brief Central library cards', () => {
  test('an owned template can be used, copied, edited, shared and deleted', () => {
    render(<BriefCentral central={fakeCentral('templates')} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
    const mine = within(card(MY_TEMPLATE));
    for (const name of [USE_TEMPLATE, 'Edit', 'Share', 'Copy', 'Delete']) {
      expect(mine.getByRole('button', { name })).toBeInTheDocument();
    }
    expect(mine.queryByRole('button', { name: '×' })).toBeNull();
    expect(mine.getByText('Shared with 2 · 1 heading · 1 prompt')).toBeInTheDocument();
    expect(mine.getByRole('button', { name: USE_TEMPLATE })).toHaveClass('brief-btn-primary');
    expect(mine.getByText('prompt')).toBeInTheDocument();
  });

  test('a shared template names its owner and can only be used or copied', () => {
    const central = fakeCentral('templates');
    render(<BriefCentral central={central} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
    const theirs = within(card('Their template'));
    expect(theirs.getByText('Shared by Priya · 1 heading · 1 prompt')).toBeInTheDocument();
    expect(theirs.getByRole('button', { name: USE_TEMPLATE })).toBeInTheDocument();
    expect(theirs.queryByRole('button', { name: /Edit/ })).toBeNull();
    expect(theirs.queryByRole('button', { name: /Share/ })).toBeNull();
    expect(theirs.queryByRole('button', { name: /Delete/ })).toBeNull();

    fireEvent.click(theirs.getByRole('button', { name: /Copy/ }));
    expect(central.copyTemplate).toHaveBeenCalledWith('t-theirs');
  });

  test('Edit opens the editor on the template, and Share opens its Share dialog', async () => {
    render(<BriefCentral central={fakeCentral('templates')} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
    fireEvent.click(within(card(MY_TEMPLATE)).getByRole('button', { name: /Edit/ }));
    expect(screen.getByText('Edit template')).toBeInTheDocument();
    expect(screen.getByDisplayValue(MY_TEMPLATE)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    fireEvent.click(within(card(MY_TEMPLATE)).getByRole('button', { name: /Share/ }));
    expect(await screen.findByText('Share “My template”')).toBeInTheDocument();
    expect(mockListShares).toHaveBeenCalledWith('template', 't-mine');
  });

  test('a shared voice can only be copied; an owned one can also be edited, shared and deleted', () => {
    const central = fakeCentral('voices');
    render(<BriefCentral central={central} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
    const theirs = within(card('Their voice'));
    expect(theirs.getByText(/by Priya/)).toBeInTheDocument();
    expect(theirs.queryByRole('button', { name: /Edit/ })).toBeNull();
    fireEvent.click(theirs.getByRole('button', { name: /Copy/ }));
    expect(central.copyVoice).toHaveBeenCalledWith('v-theirs');

    const mine = within(card('My voice'));
    expect(mine.getByRole('button', { name: /Share/ })).toBeInTheDocument();
    expect(mine.getByRole('button', { name: 'Delete' })).toBeInTheDocument();
    expect(mine.queryByRole('button', { name: USE_TEMPLATE })).toBeNull();
  });
});

const briefItem = (id: string, title: string, extra: Partial<BriefListItem> = {}): BriefListItem => ({
  id,
  title,
  query: null,
  data_source: 'wfp',
  voice_profile_id: null,
  section_count: 3,
  source_count: 12,
  owner_name: null,
  share_count: 0,
  created_at: NOW,
  updated_at: NOW,
  ...extra,
});

describe('Brief Central saved-brief cards', () => {
  test('an owned brief opens from a filled Open Brief, with Share and Delete beneath', () => {
    const onOpen = vi.fn();
    const central = fakeCentral('mine', {
      myBriefs: [briefItem('b-1', 'School feeding', { share_count: 2 })],
      voiceById: () => voice('v-mine', 'Donor memo'),
    });
    render(<BriefCentral central={central} onOpenBrief={onOpen} onCreateBrief={vi.fn()} />);
    const mine = within(card('School feeding'));

    expect(mine.getByRole('button', { name: OPEN_BRIEF })).toHaveClass('brief-btn-primary');
    expect(mine.getByRole('button', { name: 'Share' })).toBeInTheDocument();
    expect(mine.getByRole('button', { name: 'Delete' })).toBeInTheDocument();
    expect(mine.queryByRole('button', { name: '×' })).toBeNull();
    expect(mine.getByText(/^Shared with 2 · Donor memo · /)).toBeInTheDocument();

    fireEvent.click(mine.getByRole('button', { name: OPEN_BRIEF }));
    expect(onOpen).toHaveBeenCalledWith('b-1');
    fireEvent.click(mine.getByRole('button', { name: 'Delete' }));
    expect(central.removeBrief).toHaveBeenCalledWith('b-1');
  });

  test('a brief shared with me names its owner and can only be opened', () => {
    const central = fakeCentral('shared', {
      sharedBriefs: [briefItem('b-2', 'Cash transfers', { owner_name: 'Priya' })],
    });
    render(<BriefCentral central={central} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
    const theirs = within(card('Cash transfers'));
    expect(theirs.getByText(/^Shared by Priya · /)).toBeInTheDocument();
    expect(theirs.getByRole('button', { name: OPEN_BRIEF })).toBeInTheDocument();
    expect(theirs.queryByRole('button', { name: 'Share' })).toBeNull();
    expect(theirs.queryByRole('button', { name: 'Delete' })).toBeNull();
  });
});

test('sharing a template reloads the voices, whose shares it may have changed', async () => {
  const central = fakeCentral('templates');
  render(<BriefCentral central={central} onOpenBrief={vi.fn()} onCreateBrief={vi.fn()} />);
  fireEvent.click(within(card(MY_TEMPLATE)).getByRole('button', { name: /Share/ }));
  expect(await screen.findByText(/voice & tone profiles it uses that you own are shared/)).toBeInTheDocument();
  fireEvent.change(screen.getByPlaceholderText(SEARCH_PEOPLE_OR_GROUPS), { target: { value: 'OEV team' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add' }));
  await waitFor(() => expect(central.setTemplateShareCount).toHaveBeenCalledWith('t-mine', 2));
  expect(central.refreshVoices).toHaveBeenCalled();
});
