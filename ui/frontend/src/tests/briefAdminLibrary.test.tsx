import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { BriefCentral } from '../components/brief/BriefCentral';
import { filterLibraryItems } from '../components/brief/briefSearch';
import { AdminTemplateItem, AdminVoiceItem, BriefTemplate, VoiceProfile } from '../components/brief/briefTypes';
import { CentralTab, UseBriefCentralReturn } from '../components/brief/useBriefCentral';

jest.mock('../config', () => ({ __esModule: true, default: '/api', API_KEY: undefined, USER_MODULE: true }));
jest.mock('../components/brief/briefCentralApi', () => ({
  __esModule: true,
  recordTemplateUse: jest.fn(async () => ({})),
  searchShareTargets: jest.fn(async () => ({ users: [], groups: [] })),
}));

const NOW = '2026-12-01T10:00:00Z';
const TEMPLATES_TAB = 'All Templates (Admin)';
const VOICES_TAB = 'All Voice & Tone (Admin)';
const PRIYA = 'Priya Raman';
const PRIYA_EMAIL = 'priya@example.org';
const TOM = 'Tom Okello';
const TOM_EMAIL = 'tom@example.org';
const COUNTRY = 'Country evidence brief';
const SYNTHESIS = 'Evaluation synthesis';
const DONOR = 'Donor memo';
const HOUSE = 'House style';
const SEARCH_TEMPLATES = 'Search all templates by name or user';
const SEARCH_VOICES = 'Search all voice & tone profiles by name or user';

const owned = (id: string, name: string, owner: string, email: string) => ({
  id,
  name,
  description: null,
  owner_name: owner,
  owner_email: email,
  share_count: 0,
  created_at: NOW,
  updated_at: NOW,
});

const TEMPLATES: AdminTemplateItem[] = [
  {
    ...owned('t1', COUNTRY, PRIYA, PRIYA_EMAIL),
    description: 'For country offices',
    headings: [
      { num: '1', title: 'Context', sub: false, has_prompt: false },
      { num: '2', title: 'Findings', sub: false, has_prompt: true },
      { num: '2.1', title: 'Nutrition', sub: true, has_prompt: false },
    ],
    note: '3 headings · 1 prompt · used 4 times',
  },
  { ...owned('t2', SYNTHESIS, TOM, TOM_EMAIL), headings: [], note: '0 headings' },
];

const VOICES: AdminVoiceItem[] = [
  { ...owned('v1', DONOR, PRIYA, PRIYA_EMAIL), instructions_opening: 'Plain English, findings first.' },
  { ...owned('v2', HOUSE, TOM, TOM_EMAIL), instructions_opening: 'Short sentences. Active voice…' },
];

describe('filterLibraryItems', () => {
  test('an empty search shows everything', () => {
    expect(filterLibraryItems(TEMPLATES, '  ')).toEqual(TEMPLATES);
  });

  test('matches the name, or the owner’s name or email, ignoring case', () => {
    expect(filterLibraryItems(TEMPLATES, 'SYNTHESIS').map((t) => t.id)).toEqual(['t2']);
    expect(filterLibraryItems(VOICES, 'priya').map((v) => v.id)).toEqual(['v1']);
    expect(filterLibraryItems(VOICES, 'tom@example').map((v) => v.id)).toEqual(['v2']);
  });

  test('every word must match, across name and owner', () => {
    expect(filterLibraryItems(TEMPLATES, 'priya country').map((t) => t.id)).toEqual(['t1']);
    expect(filterLibraryItems(TEMPLATES, 'tom country')).toEqual([]);
  });
});

const fakeCentral = (tab: CentralTab, overrides: Partial<UseBriefCentralReturn> = {}): UseBriefCentralReturn =>
  ({
    tab,
    setTab: jest.fn(),
    myBriefs: [],
    sharedBriefs: [],
    templates: [],
    voices: [],
    allBriefs: [],
    allTemplates: TEMPLATES,
    allVoices: VOICES,
    isAdmin: true,
    loading: false,
    error: null,
    setError: jest.fn(),
    refresh: jest.fn(),
    removeBrief: jest.fn(),
    copyBrief: jest.fn(),
    saveTemplate: jest.fn(),
    copyTemplate: jest.fn().mockResolvedValue({ id: 'copy-t', name: `Copy of ${COUNTRY}` } as BriefTemplate),
    removeTemplate: jest.fn(),
    setTemplateShareCount: jest.fn(),
    saveVoice: jest.fn(),
    copyVoice: jest.fn().mockResolvedValue({ id: 'copy-v', name: `Copy of ${HOUSE}` } as VoiceProfile),
    removeVoice: jest.fn(),
    setVoiceShareCount: jest.fn(),
    refreshVoices: jest.fn().mockResolvedValue(undefined),
    voiceById: () => null,
    ...overrides,
  }) as unknown as UseBriefCentralReturn;

const show = (central: UseBriefCentralReturn) =>
  render(<BriefCentral central={central} onOpenBrief={jest.fn()} onCreateBrief={jest.fn()} />);

const card = (title: string): HTMLElement => screen.getByText(title).closest('.bc-card') as HTMLElement;

describe('the administrators’ library tabs', () => {
  test('only administrators see All Templates and All Voice & Tone', () => {
    const { rerender } = show(fakeCentral('mine', { isAdmin: false }));
    expect(screen.queryByRole('tab', { name: TEMPLATES_TAB })).toBeNull();
    expect(screen.queryByRole('tab', { name: VOICES_TAB })).toBeNull();
    rerender(<BriefCentral central={fakeCentral('mine')} onOpenBrief={jest.fn()} onCreateBrief={jest.fn()} />);
    expect(screen.getByRole('tab', { name: TEMPLATES_TAB })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: VOICES_TAB })).toBeInTheDocument();
  });

  test('the tabs open their lists', () => {
    const central = fakeCentral('mine');
    show(central);
    fireEvent.click(screen.getByRole('tab', { name: TEMPLATES_TAB }));
    expect(central.setTab).toHaveBeenCalledWith('allTemplates');
    fireEvent.click(screen.getByRole('tab', { name: VOICES_TAB }));
    expect(central.setTab).toHaveBeenCalledWith('allVoices');
  });
});

describe('the All Templates (Admin) tab', () => {
  test('lists every template with its owner, its numbered headings and its note', () => {
    show(fakeCentral('allTemplates'));
    const country = within(card(COUNTRY));
    expect(country.getByText(/^Owner: Priya Raman \(priya@example\.org\) · /)).toBeInTheDocument();
    expect(country.getByText('For country offices')).toBeInTheDocument();
    expect(country.getByText('2.1')).toBeInTheDocument();
    expect(country.getByText('Nutrition')).toBeInTheDocument();
    expect(country.getAllByText('prompt')).toHaveLength(1);
    expect(country.getByText('3 headings · 1 prompt · used 4 times')).toBeInTheDocument();
    expect(within(card(SYNTHESIS)).getByText(/^Owner: Tom Okello \(tom@example\.org\) · /)).toBeInTheDocument();
    expect(screen.getByText('2 of 2 templates')).toBeInTheDocument();
  });

  test('offers Copy only: editing, sharing, deleting and using stay with the owner', () => {
    show(fakeCentral('allTemplates'));
    const buttons = within(card(COUNTRY)).getAllByRole('button').map((b) => b.textContent?.trim());
    expect(buttons).toEqual(['Copy']);
  });

  test('the search box filters the cards by template name or user', () => {
    show(fakeCentral('allTemplates'));
    fireEvent.change(screen.getByLabelText(SEARCH_TEMPLATES), { target: { value: 'tom' } });
    expect(screen.getByText(SYNTHESIS)).toBeInTheDocument();
    expect(screen.queryByText(COUNTRY)).toBeNull();
    expect(screen.getByText('1 of 2 templates')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(SEARCH_TEMPLATES), { target: { value: 'nothing like this' } });
    expect(screen.getByText('No templates match your search.')).toBeInTheDocument();
  });

  test('Copy puts a copy in the admin’s own Templates, reloads their voices and says so', async () => {
    const central = fakeCentral('allTemplates');
    show(central);
    fireEvent.click(within(card(COUNTRY)).getByRole('button', { name: /Copy/ }));
    expect(central.copyTemplate).toHaveBeenCalledWith('t1');
    expect(await screen.findByRole('status')).toHaveTextContent(
      `Copied to your Templates as “Copy of ${COUNTRY}”.`,
    );
    // The copy may have brought voices with it.
    expect(central.refreshVoices).toHaveBeenCalledTimes(1);
  });

  test('a failed copy is reported', async () => {
    const central = fakeCentral('allTemplates', {
      copyTemplate: jest.fn().mockRejectedValue(new Error('Template not found')),
    });
    show(central);
    fireEvent.click(within(card(SYNTHESIS)).getByRole('button', { name: /Copy/ }));
    await waitFor(() => expect(central.setError).toHaveBeenCalledWith('Could not copy: Template not found'));
    expect(screen.queryByRole('status')).toBeNull();
  });

  test('an empty system says there are no templates', () => {
    show(fakeCentral('allTemplates', { allTemplates: [] }));
    expect(screen.getByText('There are no templates yet.')).toBeInTheDocument();
  });
});

describe('the All Voice & Tone (Admin) tab', () => {
  test('lists every profile with its owner and the start of its instructions', () => {
    show(fakeCentral('allVoices'));
    const donor = within(card(DONOR));
    expect(donor.getByText(/^Owner: Priya Raman \(priya@example\.org\) · /)).toBeInTheDocument();
    expect(donor.getByText('Style instructions')).toBeInTheDocument();
    expect(donor.getByText('Plain English, findings first.')).toBeInTheDocument();
    expect(within(card(HOUSE)).getByText('Short sentences. Active voice…')).toBeInTheDocument();
    expect(screen.getByText('2 of 2 profiles')).toBeInTheDocument();
  });

  test('the search box filters the cards by profile name or user', () => {
    show(fakeCentral('allVoices'));
    fireEvent.change(screen.getByLabelText(SEARCH_VOICES), { target: { value: 'priya' } });
    expect(screen.getByText(DONOR)).toBeInTheDocument();
    expect(screen.queryByText(HOUSE)).toBeNull();
    expect(screen.getByText('1 of 2 profiles')).toBeInTheDocument();
  });

  test('Copy puts a copy in the admin’s own profiles and says so', async () => {
    const central = fakeCentral('allVoices');
    show(central);
    const buttons = within(card(HOUSE)).getAllByRole('button');
    expect(buttons.map((b) => b.textContent?.trim())).toEqual(['Copy']);
    fireEvent.click(buttons[0]);
    expect(central.copyVoice).toHaveBeenCalledWith('v2');
    expect(await screen.findByRole('status')).toHaveTextContent(
      `Copied to your Voice & tone profiles as “Copy of ${HOUSE}”.`,
    );
  });

  test('while the lists load, a spinner shows in place of the cards', () => {
    show(fakeCentral('allVoices', { loading: true }));
    expect(screen.queryByText(DONOR)).toBeNull();
    expect(screen.queryByLabelText(SEARCH_VOICES)).toBeNull();
  });
});
