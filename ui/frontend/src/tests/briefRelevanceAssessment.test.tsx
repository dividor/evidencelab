import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import AssertionResultRow from '../components/admin/testing/AssertionResultRow';

const title = 'Relevance to the template and section';
const CREWS_REPORTED_FASTER_REPAIRS = 'Crews reported faster repairs.';
const THE_SECOND_WORKSHOP_IS_MISSING = 'The second workshop is missing.';
const SECTION_TEXT_AND_REFERENCES = 'Section text and references';
const TEXT_2_SERVICE_LOG = '[2] Service log';

const saved = {
  actual_output: { capability: 'brief', summary: 'Repair times fell [2].', words: 3, written: true,
    sources: [{ index: 2, title: 'Service log', text: CREWS_REPORTED_FASTER_REPAIRS }] },
  brief_evidence: {
    paragraphs: [[{ parts: [{ text: 'Repair times fell ' }, { text: '[2]', marker: true }, { text: '.' }], references: [0] }]],
    references: [{ label: '2', source_position: 0 }],
  },
};

test('shows deductions first and opens the positives, section and individual excerpts on request', async () => {
  render(<AssertionResultRow testResult={saved} result={{ type: 'llm_judge', label: title, passed: false,
    score: 0.7, message: THE_SECOND_WORKSHOP_IS_MISSING, relevance: {
      negatives: [THE_SECOND_WORKSHOP_IS_MISSING], positives: ['Describes the repair work.'],
    } }} />);
  fireEvent.click(screen.getByText(title));
  expect(await screen.findByText(THE_SECOND_WORKSHOP_IS_MISSING)).toBeVisible();
  const positives = screen.getByText('Positives:');
  expect(positives.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(positives);
  expect(screen.getByText('Describes the repair work.')).toBeVisible();
  const section = screen.getByText(SECTION_TEXT_AND_REFERENCES);
  expect(section.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(section);
  const ref = screen.getByText(TEXT_2_SERVICE_LOG);
  expect(ref.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(ref);
  expect(screen.getByText(CREWS_REPORTED_FASTER_REPAIRS)).toBeVisible();
});

test('keeps the original assessment available for earlier grades without structured findings', async () => {
  render(<AssertionResultRow testResult={saved} result={{ type: 'llm_judge', label: title,
    passed: false, score: 0.9, message: 'Historical assessment.' }} />);
  fireEvent.click(screen.getByText(title));
  fireEvent.click(await screen.findByText('Original assessment'));
  expect(screen.getByText('Historical assessment.')).toBeVisible();
  expect(screen.queryByText('Negatives:')).toBeNull();
});

test.each([true, false])('Word count shows section text and references when applicable is %s', async applicable => {
  const message = applicable ? '3 words of 5 requested.' : 'This section has no word target.';
  render(<AssertionResultRow testResult={saved} result={{ type: 'brief_length', passed: false, message, applicable }} />);
  fireEvent.click(screen.getByText('Word count'));
  expect(await screen.findByText(message)).toBeVisible();
  expect(screen.queryByText('Section claims')).toBeNull();
  const section = screen.getByText(SECTION_TEXT_AND_REFERENCES);
  expect(section.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(section);
  const reference = screen.getByText(TEXT_2_SERVICE_LOG);
  expect(reference.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(reference);
  expect(screen.getByText(CREWS_REPORTED_FASTER_REPAIRS)).toBeVisible();
});

test.each([
  ['brief_writing', 'Paragraph development and flow'],
  ['llm_judge', 'Paragraph development and flow'],
  ['brief_paragraphs', 'One-sentence paragraphs'],
  ['brief_structure', 'Format and citations'],
])('%s keeps claims visible and the section and its references independently expandable', async (type, label) => {
  render(<AssertionResultRow testResult={saved} result={{ type, label, passed: false, message: 'Reviewed the section.' }} />);
  fireEvent.click(screen.getByText(label));
  expect(await screen.findByText('Claim 1')).toBeVisible();
  const section = screen.getByText(SECTION_TEXT_AND_REFERENCES);
  const block = section.closest('details')!;
  expect(block).not.toHaveAttribute('open');
  fireEvent.click(section);
  expect(within(block).getByRole('button', { name: 'Show cited passages [2]' }).parentElement)
    .toHaveTextContent('Repair times fell [2].');
  const reference = within(block).getByText(TEXT_2_SERVICE_LOG);
  expect(reference.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(reference);
  expect(within(block).getByText(CREWS_REPORTED_FASTER_REPAIRS)).toBeVisible();
});


test('identifies a section-level technical error without attributing it to any claim', () => {
  const message = 'The repetition judge could not verify its quoted text against both sections.';
  render(<AssertionResultRow testResult={saved} result={{ type: 'brief_overlap', error: true, message }} />);
  expect(screen.getByText('Cross-section repetition')).toBeVisible();
  expect(screen.getByText('Section grading error')).toBeVisible();
  expect(screen.getByText(message)).toBeVisible();
});

test('a check that could not be graded keeps its row, with an error pill, the reason and the error itself', () => {
  const message = 'The repetition judge could not verify its quoted text against both sections.';
  const error_detail = 'UnverifiedOverlapQuote: could not verify\nValidationError: 1 validation error for OverlapVerdict';
  render(<AssertionResultRow testResult={saved} result={{ type: 'brief_overlap', error: true, message, error_detail }} />);

  const pill = screen.getByText('error');
  expect(pill).toHaveClass('testing-badge', 'testing-badge-error');
  expect(screen.getByText('Cross-section repetition')).toBeVisible();
  expect(screen.getByText(message)).toBeVisible();
  const details = screen.getByText('Error details').closest('details')!;
  expect(details).not.toHaveAttribute('open');
  expect(within(details).getByText(/1 validation error for OverlapVerdict/)).toBeInTheDocument();
});

test('an errored check with no recorded error shows its reason and no empty details', () => {
  render(<AssertionResultRow testResult={saved} result={{ type: 'brief_relevance', error: true, message: 'The judge timed out before returning a grade.' }} />);

  expect(screen.getByText('error')).toHaveClass('testing-badge-error');
  expect(screen.getByText('The judge timed out before returning a grade.')).toBeVisible();
  expect(screen.queryByText('Error details')).not.toBeInTheDocument();
});
