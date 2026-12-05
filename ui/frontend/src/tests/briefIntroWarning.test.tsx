import React from 'react';
import { render, screen } from '@testing-library/react';
import { BriefSectionAudit } from '../components/brief/BriefSectionAudit';

vi.mock('../config', () => ({ __esModule: true, default: '/api', API_KEY: undefined, USER_MODULE: false }));

test('the Log shows a note on the run that kept an introduction with headings', () => {
  render(
    <BriefSectionAudit
      title="Education outcomes"
      audit={[{ id: 'e1', kind: 'generate', at: Date.now(), question: 'Education outcomes', note: 'Kept with 1 heading.' }]}
      pendingRunId={null}
      onShowChanges={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  expect(screen.getByText('Note')).toBeInTheDocument();
  expect(screen.getByText(/Kept with 1 heading\./)).toBeInTheDocument();
});
