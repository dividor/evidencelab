import type { Mocked } from 'vitest';
import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import BriefCheckDetail from '../components/admin/testing/BriefCheckDetail';
import BriefCheckList from '../components/admin/testing/BriefCheckList';
import BriefTestingManager from '../components/admin/BriefTestingManager';
import { EMPTY_FILTERS, filterPassages } from '../components/admin/testing/citationCheckFormat';
import type { BriefCitationCheckPassage } from '../types/testing';

vi.mock('../config', () => ({ __esModule: true, default: '/api', APP_BASE_PATH: '' }));
vi.mock('axios');
const TEST_TEXT_1 = 'Showing 3 of 3 passages.';
const TEST_TEXT_2 = 'Expand Costs';
const TEST_TEXT_3 = 'Expand Background';

const mockedAxios = axios as Mocked<typeof axios>;

const TS = '2026-09-24T10:00:00Z';
const KENYA = 'Kenya evaluation';
const BRIEF_TITLE = 'School feeding';
const GIRLS = 'Girls benefited most.';
const EXPORT = 'Download Excel';
const CHECKS_PATH = 'brief-checks';
const SKIPPED_TILE = 'Reference lines skipped';

const check = {
  id: 'chk1',
  brief_id: 'b1',
  brief_title: BRIEF_TITLE,
  status: 'completed',
  judge_model: 'gpt-4.1-mini',
  model_combo: 'Azure Foundry',
  brief_version_number: 4,
  brief_changed: true,
  created_at: TS,
  summary_stats: {
    total: 3,
    verdicts: { supported: 1, partially_supported: 1, unsupported: 1, cannot_assess: 0 },
    flagged: 2,
    flagged_share: 0.67,
    quote_not_in_source: 1,
    by_section: [
      { brief_section: 'Dropout', supported: 1, partially_supported: 1, unsupported: 1, cannot_assess: 0, total: 3, flagged_share: 0.67 },
    ],
    duration_ms: 1500,
    total_tokens: 1200,
    cost_usd: 0.002,
  },
};

const passage = (over: Partial<BriefCitationCheckPassage>): BriefCitationCheckPassage => ({
  id: 'p', passage_id: 1, brief_section: 'Dropout', passage: 'Dropout fell.', citations: '1',
  documents: `[1] ${KENYA}`, sources: [{ index: 1, title: KENYA, page: 4, pdf_url: 'https://x/y.pdf', excerpt: 'Dropout fell from 12 to 7 percent.' }],
  dangling_citations: '', verdict: 'supported', flagged: false, confidence: 0.9, problems: [],
  explanation: 'Matches the excerpt.', supporting_quotes: [{ citation: 1, quote: 'Dropout fell from 12 to 7 percent', status: 'verbatim' }],
  quotes_verified: '1/1', quote_not_in_source: false, ...over,
});

const passages = [
  passage({ id: 'p1', passage_id: 1 }),
  passage({ id: 'p2', passage_id: 2, passage: GIRLS, verdict: 'partially_supported', flagged: true, problems: ['Excerpt does not mention girls.'], quote_not_in_source: true, supporting_quotes: [{ citation: 1, quote: 'girls benefited', status: 'missing' }], quotes_verified: '0/1' }),
  passage({ id: 'p3', passage_id: 3, brief_section: 'Costs', passage: 'Costs halved.', verdict: 'unsupported', flagged: true, confidence: 0.4 }),
];

const CASH = 'Cash transfers';
const NUTRITION = 'Nutrition outcomes';
const briefs = [
  { id: 'b1', title: BRIEF_TITLE, data_source: 'wfp', updated_at: TS, owner_name: 'Jan', access: 'own', researched_sections: 2, cited_passages: 3, last_check: check },
  { id: 'b2', title: CASH, data_source: 'wfp', updated_at: TS, owner_name: 'Ana', access: 'shared', researched_sections: 1, cited_passages: 0, last_check: null },
  { id: 'b3', title: NUTRITION, data_source: 'wfp', updated_at: TS, owner_name: 'Bo', access: 'other', researched_sections: 1, cited_passages: 2, last_check: null },
];

beforeEach(() => {
  vi.clearAllMocks();
  mockedAxios.get.mockImplementation((url: string) => {
    if (url.includes('/testing/briefs')) return Promise.resolve({ data: briefs });
    if (url.includes('/config/model-combos')) return Promise.resolve({ data: { 'Azure Foundry': {}, 'Google Vertex': {} } });
    if (url.includes('/testing/brief-checks/chk1')) return Promise.resolve({ data: { ...check, passages } });
    return Promise.resolve({ data: [] });
  });
});

describe('filterPassages', () => {
  test('combines verdict, flagged, quote and section filters', () => {
    expect(filterPassages(passages, EMPTY_FILTERS)).toHaveLength(3);
    expect(filterPassages(passages, { ...EMPTY_FILTERS, flaggedOnly: true }).map((p) => p.passage_id)).toEqual([2, 3]);
    expect(filterPassages(passages, { ...EMPTY_FILTERS, quoteNotInSource: true }).map((p) => p.passage_id)).toEqual([2]);
    expect(filterPassages(passages, { ...EMPTY_FILTERS, verdicts: new Set(['unsupported']) }).map((p) => p.passage_id)).toEqual([3]);
    expect(filterPassages(passages, { ...EMPTY_FILTERS, section: 'Costs' }).map((p) => p.passage_id)).toEqual([3]);
    expect(filterPassages(passages, { ...EMPTY_FILTERS, search: 'GIRLS' }).map((p) => p.passage_id)).toEqual([2]);
  });
});

describe('BriefTestingManager', () => {
  test('lists briefs and opens a check without a combo picker', async () => {
    render(<BriefTestingManager dataSource="wfp" modelCombo="Google Vertex" onResultClick={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(BRIEF_TITLE)).toBeInTheDocument());
    expect(screen.getByRole('heading', { name: 'Saved Briefs' })).toBeVisible();
    expect(screen.getByRole('region', { name: 'Saved briefs table' })).toContainElement(screen.getByRole('table'));
    expect(screen.queryByLabelText('Judge model combo')).toBeNull();
    expect(screen.queryByText(/summarisation model/)).toBeNull();
    expect(screen.queryByRole('link', { name: BRIEF_TITLE })).toBeNull();
    fireEvent.click(screen.getByText(BRIEF_TITLE));
    await waitFor(() => expect(screen.getByRole('button', { name: /Briefs/ })).toBeInTheDocument());
  });
});

describe('BriefCheckList', () => {
  test("lists own, shared and other users' briefs, scopes them, and starts a check with the inherited combo", async () => {
    mockedAxios.post.mockResolvedValue({ data: { ...check, id: 'chk2', status: 'pending' } });
    const onOpenCheck = vi.fn();
    render(<BriefCheckList modelCombo="Google Vertex" onOpenCheck={onOpenCheck} />);
    await waitFor(() => expect(screen.getByText(CASH)).toBeInTheDocument());
    expect(screen.getByRole('table', {name: 'Saved briefs'})).toBeVisible();
    expect(screen.getByRole('columnheader', {name: 'Status'})).toBeVisible();
    expect(screen.getByText(NUTRITION)).toBeInTheDocument();
    expect(screen.getByText('Citation check · 2 of 3 flagged (67%)')).toBeInTheDocument();
    expect(screen.getAllByText('shared')).toHaveLength(1);
    // The last check names the version it judged; the brief has moved on since.
    expect(screen.getByTitle('The brief version this check judged')).toHaveTextContent('v4');
    expect(screen.getByText('brief changed since')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Shared with me' }));
    expect(screen.queryByText(BRIEF_TITLE)).toBeNull();
    expect(screen.queryByText(NUTRITION)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Other users' }));
    expect(screen.getByText(NUTRITION)).toBeInTheDocument();
    expect(screen.queryByText(CASH)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Mine' }));
    expect(screen.getByText(BRIEF_TITLE)).toBeInTheDocument();
    expect(screen.queryByText(NUTRITION)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'All' }));

    const runButtons = screen.getAllByRole('button', { name: 'Run check' });
    expect(runButtons[1]).toBeEnabled(); // written text with no citations still needs review
    fireEvent.click(runButtons[0]);
    await waitFor(() => expect(onOpenCheck).toHaveBeenCalledWith(expect.objectContaining({ id: 'chk2' })));
    expect(mockedAxios.post).toHaveBeenCalledWith('/api/testing/brief-checks', {
      brief_id: 'b1',
      model_combo: 'Google Vertex',
    });
  });
});

describe('BriefCheckDetail', () => {
  test('shows the summary, filters the table and expands a passage', async () => {
    const onResultClick = vi.fn();
    render(<BriefCheckDetail checkId={check.id} dataSource="wfp" onBack={vi.fn()} onResultClick={onResultClick} />);
    expect(screen.getByRole('status', { name: 'Loading citation check' })).toHaveClass('search-loading-wandering');
    await waitFor(() => expect(screen.getByText(TEST_TEXT_1, { exact: false })).toBeInTheDocument());
    expect(screen.getByText(/brief version 4/)).toBeInTheDocument();
    expect(screen.getByText(/· ran 1\.5 s/)).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('its results describe version 4, not the brief as it is now');
    expect(screen.queryByRole('columnheader', { name: 'Documents' })).toBeNull();
    fireEvent.click(screen.getAllByRole('button', { name: '[1]' })[0]);
    expect(onResultClick).toHaveBeenCalledWith(
      expect.objectContaining({ doc_id: '', title: KENYA, page_num: 4, text: 'Dropout fell from 12 to 7 percent.', data_source: 'wfp' }),
    );
    const briefLink = screen.getByRole('link', { name: BRIEF_TITLE });
    expect(briefLink).toHaveAttribute('href', '/brief/b1');
    expect(briefLink).toHaveAttribute('target', '_blank');
    expect(screen.getByText(GIRLS)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Flagged only'));
    expect(screen.getByText('Showing 2 of 3 passages.', { exact: false })).toBeInTheDocument();
    expect(screen.queryByText('Dropout fell.')).toBeNull();

    fireEvent.click(screen.getByLabelText('Quote not in source'));
    expect(screen.getByText('Showing 1 of 3 passages.', { exact: false })).toBeInTheDocument();

    // Each row carries a caret that flips when the passage is expanded.
    expect(screen.getByRole('columnheader', { name: 'expand' })).toBeInTheDocument();
    const girlsRow = screen.getByText(GIRLS).closest('tr') as HTMLTableRowElement;
    expect(girlsRow).toHaveAttribute('aria-expanded', 'false');
    expect(girlsRow).toHaveTextContent('▸');
    fireEvent.click(screen.getByText(GIRLS));
    expect(girlsRow).toHaveAttribute('aria-expanded', 'true');
    expect(girlsRow).toHaveTextContent('▾');
    expect(screen.getByText('Excerpt does not mention girls.')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /copy, word for word/ })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Quotes verified' })).toHaveAttribute('title', expect.stringContaining('Found / given'));
    expect(screen.queryByRole('columnheader', { name: 'Flagged share' })).toBeNull();
    expect(screen.getByText('missing')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: `[1] ${KENYA}, p. 4` }));
    expect(onResultClick).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    expect(screen.getByText(TEST_TEXT_1, { exact: false })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: EXPORT })).toBeEnabled();
    // A check made before the count existed shows no tile for it.
    expect(screen.queryByText(SKIPPED_TILE)).toBeNull();
  });

  test('a running check shows progress and disables export', async () => {
    mockedAxios.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes(CHECKS_PATH)
          ? { ...check, status: 'running', started_at: new Date(Date.now() - 75_000).toISOString(), summary_stats: { progress: { completed: 1, total: 3 } }, passages: [passages[0]] }
          : [],
      }),
    );
    render(<BriefCheckDetail checkId={check.id} dataSource="wfp" onBack={vi.fn()} />);
    await waitFor(() => expect(screen.getByText('1 of 3 passages judged')).toBeInTheDocument());
    expect(within(screen.getByRole('status')).getByText('33%')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: EXPORT })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeEnabled();
    expect(screen.getByText(/· running for 1 min 1[45] s/)).toBeInTheDocument();
  });

  test('a check that stopped early says why and still exports the passages it judged', async () => {
    const reason = 'no progress for 20 min: the api copy running it stopped (orphaned task)';
    mockedAxios.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes(CHECKS_PATH)
          ? { ...check, status: 'failed', summary_stats: { error: reason }, passages: [passages[0]] }
          : [],
      }),
    );
    render(<BriefCheckDetail check={{ ...check, status: 'failed' } as never} dataSource="wfp" onBack={jest.fn()} />);
    await waitFor(() => expect(screen.getByText(reason)).toBeInTheDocument());
    expect(screen.getByText('Showing 1 of 1 passages.', { exact: false })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: EXPORT })).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
  });

  test('a failed check without passages has nothing to export', async () => {
    mockedAxios.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes(CHECKS_PATH) ? { ...check, status: 'failed', summary_stats: {}, passages: [] } : [],
      }),
    );
    render(<BriefCheckDetail check={{ ...check, status: 'failed' } as never} dataSource="wfp" onBack={jest.fn()} />);
    await waitFor(() => expect(screen.getByText('The check failed.')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: EXPORT })).toBeDisabled();
  });

  test('the summary counts the reference lines the check skipped', async () => {
    mockedAxios.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes(CHECKS_PATH)
          ? { ...check, summary_stats: { ...check.summary_stats, reference_lines_skipped: 30 }, passages }
          : [],
      }),
    );
    render(<BriefCheckDetail check={check as never} dataSource="wfp" onBack={jest.fn()} />);
    await waitFor(() => expect(screen.getByText(SKIPPED_TILE)).toBeInTheDocument());
    const tile = screen.getByText(SKIPPED_TILE).closest('div') as HTMLElement;
    expect(tile).toHaveTextContent('30');
    expect(tile).toHaveAttribute('title', expect.stringContaining('not claims'));
  });
});

test('a saved-check URL opens the check directly and fetches its saved passages', async () => {
  window.history.replaceState(null, '', '/admin?admin_page=testing-brief&admin_check=chk1');
  render(<BriefTestingManager dataSource="wfp" modelCombo="Google Vertex" />);
  expect(await screen.findByText(TEST_TEXT_1, {exact:false})).toBeVisible();
  expect(mockedAxios.get).toHaveBeenCalledWith('/api/testing/brief-checks/chk1');
});

test('a full check opens its section grades and the evidence behind an uncited claim', async () => {
  mockedAxios.get.mockResolvedValue({data:{...check,check_kind:'full',passages,
    section_results:[{section_id:'s1',number:'1',heading:'Costs',status:'fail',
      actual_output:{capability:'brief',written:true,summary:'Costs doubled.',sources:[],words:2},
      brief_evidence:{paragraphs:[[{parts:[{text:'Costs doubled.'}],references:[]}]],references:[]},
      assertion_results:[{type:'brief_factual',passed:false,score:0,message:'',
        claim_grades:[{claim:1,score:0,passed:false,reason:'No supporting citation.'}]}]}]}});
  render(<BriefCheckDetail checkId="chk1" dataSource="uneg" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', {name:TEST_TEXT_2}));
  fireEvent.click(screen.getByText('Factual support from citations'));
  expect(await screen.findByText('No supporting citation.')).toBeVisible();
  expect(screen.getByText('No citation on this sentence.')).toBeVisible();
});

test('shows every section before the optional passage report for a completed full check', async () => {
  const sections = ['Background', 'Costs'].map((heading, index) => ({
    section_id: String(index), number: String(index + 1), heading, status: index ? 'fail' : 'pass',
    actual_output: { capability: 'brief' }, assertion_results: [],
  }));
  mockedAxios.get.mockResolvedValue({ data: { ...check, check_kind: 'full', passages,
    summary_stats: { ...check.summary_stats, section_counts: { pass: 1, fail: 1, error: 0 } },
    section_results: sections } });
  render(<BriefCheckDetail checkId={check.id} dataSource="uneg" onBack={vi.fn()} />);
  expect(await screen.findByRole('button', {name:TEST_TEXT_3})).toBeVisible();
  expect(screen.getByRole('table', {name:'Section and brief'})).toBeVisible();
  expect(screen.getByRole('button', {name:TEST_TEXT_2})).toBeVisible();
  expect(screen.getByText(/1 passed · 1 failed · 0 with errors/)).toBeVisible();
  const report = screen.getByText('Passage evidence and run statistics');
  expect(report.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(screen.getByRole('button', { name: 'Show sections needing attention' }));
  expect(screen.queryByRole('button', {name:TEST_TEXT_3})).toBeNull();
  expect(screen.getByRole('button', {name:TEST_TEXT_2})).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Show all sections' }));
  expect(screen.getByRole('button', {name:TEST_TEXT_3})).toBeVisible();
  fireEvent.click(report);
  expect(screen.getByText(TEST_TEXT_1, {exact:false})).toBeVisible();
});

test('a running check displays graded and queued sections in the same table', async () => {
  mockedAxios.get.mockResolvedValue({data: {...check, check_kind:'full', status:'running', passages:[],
    summary_stats:{progress:{completed:1,total:3,remaining_sections:[
      {template:BRIEF_TITLE,heading:'Methods',number:'2'}, {template:BRIEF_TITLE,heading:'Limits',number:'3'},
    ]}},
    section_results:[{section_id:'s1',number:'1',heading:'Costs',status:'fail',score:0,
      factual_claim_mean_score:0.75,factual_claim_pass_rate:0.5,assertion_results:[]}]
  }});
  render(<BriefCheckDetail checkId="chk1" dataSource="uneg" onBack={vi.fn()} />);
  const table = await screen.findByRole('table', {name:'Section and brief'});
  expect(table).toHaveTextContent('Factual Claim Mean Score');
  expect(table).toHaveTextContent('Factual Claim Pass Rate');
  const completed = screen.getByRole('button',{name:TEST_TEXT_2}).closest('tr');
  expect(completed).toHaveTextContent('0.75');
  expect(completed).toHaveTextContent('50%');
  expect(table).toHaveTextContent('Running');
  expect(table).toHaveTextContent('Queued');
});

test('verbatim claims in result rows use the shared quotation style', async () => {
  render(<BriefCheckDetail dataSource="wfp" checkId="chk1" onBack={vi.fn()} />);
  const claim = await screen.findByText(GIRLS, { selector: 'q' });
  expect(claim.closest('blockquote')).toHaveClass('claim-verbatim');
});

const BRIEF_CHECKS_CHK1 = '/brief-checks/chk1';

describe('a running check asks one small question at a time', () => {
  const running = (completed: number) => ({...check, check_kind: 'full', status: 'running', passages: [],
    summary_stats: {progress: {completed, total: 3, remaining_sections: []}},
    section_results: Array.from({length: completed}, (_, i) => ({section_id: `s${i}`, number: `${i + 1}`,
      heading: `Section ${i + 1}`, status: 'pass', score: 1, assertion_results: []}))});
  const calls = (suffix: string) => mockedAxios.get.mock.calls.filter(([url]) => String(url).endsWith(suffix)).length;
  const tick = async () => { await act(async () => { vi.advanceTimersByTime(2000); }); };
  let progress = running(1);
  let results = running(1);

  beforeEach(() => {
    vi.useFakeTimers();
    progress = running(1);
    results = running(1);
    mockedAxios.get.mockImplementation((url: string) =>
      Promise.resolve({data: url.endsWith('/progress') ? progress : results}));
  });
  afterEach(() => vi.useRealTimers());

  test('asks for progress, and for the results again only when another section is done', async () => {
    render(<BriefCheckDetail checkId="chk1" dataSource="uneg" onBack={vi.fn()} />);
    await act(async () => {});
    expect(calls(BRIEF_CHECKS_CHK1)).toBe(1);

    await tick();
    await tick();
    expect(calls('/progress')).toBe(2);
    expect(calls(BRIEF_CHECKS_CHK1)).toBe(1);

    progress = running(2);
    results = running(2);
    await tick();
    expect(calls(BRIEF_CHECKS_CHK1)).toBe(2);
    expect(screen.getByRole('button', {name: 'Expand Section 2'})).toBeInTheDocument();
  });

  test('fetches the results once more when the check finishes, then stops asking', async () => {
    render(<BriefCheckDetail checkId="chk1" dataSource="uneg" onBack={vi.fn()} />);
    await act(async () => {});
    progress = {...check, check_kind: 'full', status: 'completed', passages: [], summary_stats: {}, section_results: []};
    results = progress;

    await tick();
    expect(calls(BRIEF_CHECKS_CHK1)).toBe(2);
    const asked = mockedAxios.get.mock.calls.length;
    await tick();
    await tick();
    expect(mockedAxios.get.mock.calls.length).toBe(asked);
  });

  test('does not ask again while an answer is still on its way', async () => {
    render(<BriefCheckDetail checkId="chk1" dataSource="uneg" onBack={vi.fn()} />);
    await act(async () => {});
    mockedAxios.get.mockImplementation(() => new Promise(() => {}));

    for (let i = 0; i < 10; i += 1) await tick();

    expect(calls('/progress')).toBe(1);
    expect(calls(BRIEF_CHECKS_CHK1)).toBe(1);
  });
});

describe('the list of briefs while a check runs', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  test('lists the briefs again only after the last answer arrived', async () => {
    const active = briefs.map((b) => (b.id === 'b1' ? {...b, last_check: {...check, status: 'running'}} : b));
    mockedAxios.get.mockResolvedValue({data: active});
    render(<BriefCheckList modelCombo="Azure Foundry" onOpenCheck={vi.fn()} />);
    await act(async () => {});
    const listed = () => mockedAxios.get.mock.calls.filter(([url]) => String(url).endsWith('/testing/briefs')).length;
    expect(listed()).toBe(1);

    await act(async () => { vi.advanceTimersByTime(2000); });
    expect(listed()).toBe(2);

    mockedAxios.get.mockImplementation(() => new Promise(() => {}));
    for (let i = 0; i < 10; i += 1) await act(async () => { vi.advanceTimersByTime(2000); });
    expect(listed()).toBe(3);
  });
});
