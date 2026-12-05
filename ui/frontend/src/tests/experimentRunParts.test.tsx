import React from 'react';
import { render, screen } from '@testing-library/react';
import { RunBody, RunHeaderMetrics, RunResults } from '../components/admin/testing/ExperimentDetail';
import type { TestRun } from '../types/testing';

vi.mock('../config', () => ({ __esModule: true, default: '/api' }));

const TS = '2026-06-25T16:58:28Z';
const NO_RESULTS = 'No results.';
const RUNNING_NOTE = 'Running — results appear here as each case finishes…';

const run = (fields: Partial<TestRun> = {}): TestRun => ({
  id: 'r1',
  experiment_id: 'e1',
  run_number: 2,
  status: 'completed',
  summary_stats: null,
  started_at: TS,
  finished_at: TS,
  created_at: TS,
  results: [],
  ...fields,
} as TestRun);

describe('ExperimentDetail: RunHeaderMetrics', () => {
  test('a running run with progress shows how many cases are done', () => {
    const { container } = render(
      <RunHeaderMetrics stats={{ progress: { completed: 3, total: 5 } }} active unit="case" />,
    );

    expect(container.textContent).toBe('3/5cases');
  });

  test('a finished run shows its pass rate, mean score and duration', () => {
    const { container } = render(
      <RunHeaderMetrics stats={{ pass_rate: 0.5, mean_score: 0.75, duration_ms: 1234 }} active={false} unit="case" />,
    );

    expect(screen.getByText('pass')).toBeInTheDocument();
    expect(screen.getByText('Mean Total Score')).toBeInTheDocument();
    expect(container.querySelector('.testing-passrate--warn')).not.toBeNull();
  });

  test('a running run without progress yet shows the scores', () => {
    const { container } = render(<RunHeaderMetrics stats={null} active unit="section" />);

    expect(screen.getByText('pass')).toBeInTheDocument();
    expect(container.querySelector('.testing-passrate--none')).not.toBeNull();
  });
});

describe('ExperimentDetail: RunResults', () => {
  test('a finished run without results says so, across the case columns', () => {
    render(<RunResults run={run()} caseInputs={{}} brief={false} active={false} />);

    const cell = screen.getByText(NO_RESULTS);
    expect(cell).toHaveAttribute('colspan', '6');
    expect(screen.getByRole('table', { name: 'Case' })).toBeInTheDocument();
  });

  test('a running Brief run without results says they will appear, across the section columns', () => {
    render(<RunResults run={run({ status: 'running' })} caseInputs={{}} brief active />);

    expect(screen.getByText(RUNNING_NOTE)).toHaveAttribute('colspan', '8');
    expect(screen.getByRole('table', { name: 'Section and template' })).toBeInTheDocument();
  });

  test('sections still to run replace the empty message', () => {
    const stats = { progress: { completed: 0, total: 1, remaining_sections: [{ number: '1', heading: 'Context' }] } };
    render(<RunResults run={run({ status: 'running', summary_stats: stats } as Partial<TestRun>)} caseInputs={{}} brief active />);

    expect(screen.queryByText(RUNNING_NOTE)).toBeNull();
    expect(screen.getByText('Running')).toBeInTheDocument();
  });
});

describe('ExperimentDetail: RunBody', () => {
  test('shows the run\'s error and its results', () => {
    render(<RunBody run={run({ summary_stats: { error: 'Model timed out' } } as Partial<TestRun>)} caseInputs={{}}
      brief={false} active={false} unit="case" />);

    expect(screen.getByText('Run error: Model timed out')).toBeInTheDocument();
    expect(screen.getByText(NO_RESULTS)).toBeInTheDocument();
  });

  test('shows a progress bar only while the run is active', () => {
    const stats = { progress: { completed: 1, total: 4 } };
    const { rerender } = render(<RunBody run={run({ summary_stats: stats } as Partial<TestRun>)} caseInputs={{}}
      brief={false} active unit="case" />);
    expect(screen.getByRole('progressbar')).toBeInTheDocument();

    rerender(<RunBody run={run({ summary_stats: stats } as Partial<TestRun>)} caseInputs={{}}
      brief={false} active={false} unit="case" />);
    expect(screen.queryByRole('progressbar')).toBeNull();
  });
});
