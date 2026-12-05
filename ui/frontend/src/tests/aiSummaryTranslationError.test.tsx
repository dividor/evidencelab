import React from 'react';
import { render, screen } from '@testing-library/react';
import { AiSummaryPanel } from '../components/AiSummaryPanel';

const renderPanel = (translationError?: string | null) =>
  render(
    <AiSummaryPanel
      enabled aiSummaryExpanded aiSummaryCollapsed={false} aiSummaryLoading={false}
      aiSummary="The programme raised enrolment." results={[]}
      aiPrompt="" showPromptModal={false} onResultClick={vi.fn()}
      onOpenPrompt={vi.fn()} onClosePrompt={vi.fn()}
      onToggleExpanded={vi.fn()} onToggleCollapsed={vi.fn()}
      onLanguageChange={vi.fn()}
      translatedSummary={null} translatedLang={null}
      translationError={translationError}
    />,
  );

test('a failed AI summary translation is shown as an error', () => {
  renderPanel('Translation failed. Please try again.');

  expect(screen.getByRole('alert')).toHaveTextContent('Translation failed. Please try again.');
  // The summary stays in English and the picker says so: nothing is shown as
  // a translation that did not happen.
  expect(screen.getByRole('combobox', { name: 'Language' })).toHaveValue('en');
});

test('no translation error is shown when none happened', () => {
  renderPanel(null);

  expect(screen.queryByRole('alert')).toBeNull();
});
