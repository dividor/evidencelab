import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { FactCheckClaim, SectionToolbar, StartResearchAction } from '../components/brief/BriefDocument';
import type { BriefSection } from '../components/brief/briefTypes';
import type { UseBriefReturn } from '../components/brief/useBrief';
import type { UseBriefFactCheckReturn } from '../components/brief/useBriefFactCheck';
import type { BriefFactCheckMark } from '../types/testing';

const section: BriefSection = {
  id: 'findings',
  title: 'Findings',
  level: 1,
  status: 'done',
  progress: 100,
  content: 'School attendance improved.',
  sources: [],
  activity: [],
};

const SECTION_HISTORY = 'Section History (2)';
const ASK_AI_FINDINGS = 'Ask AI for Findings';
const START_RESEARCH = 'Start deep research →';

const renderToolbar = (props: Partial<React.ComponentProps<typeof SectionToolbar>> = {}) => {
  const handlers = {
    onToggleEdit: vi.fn(),
    onRegenerate: vi.fn(),
    onAiEdit: vi.fn(),
    onAiUpdate: vi.fn(),
    onOpenLog: vi.fn(),
  };
  const view = render(
    <SectionToolbar done readOnly={false} section={section} showLog auditCount={2}
      checkingFacts={false} editing={false} {...handlers} {...props} />,
  );
  return { ...view, handlers };
};

describe('SectionToolbar', () => {
  test('shows nothing until the section is done', () => {
    const { container } = renderToolbar({ done: false });

    expect(container).toBeEmptyDOMElement();
  });

  test('the owner gets the section tools', () => {
    const { handlers } = renderToolbar();

    expect(screen.getByRole('button', { name: ASK_AI_FINDINGS })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Edit/ }));
    expect(handlers.onToggleEdit).toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: SECTION_HISTORY })).not.toBeInTheDocument();
  });

  test('a viewer gets only the Log', () => {
    const { handlers } = renderToolbar({ readOnly: true });

    expect(screen.queryByRole('button', { name: ASK_AI_FINDINGS })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: SECTION_HISTORY }));
    expect(handlers.onOpenLog).toHaveBeenCalled();
  });

  test('a viewer of a brief with no stored Log gets nothing', () => {
    const { container } = renderToolbar({ readOnly: true, showLog: false });

    expect(container).toBeEmptyDOMElement();
  });

  test('a section whose generation failed offers AI Generate, otherwise AI Regenerate', () => {
    renderToolbar({ section: { ...section, researchFailure: { mode: 'generate', message: 'Timed out' } } });
    fireEvent.click(screen.getByRole('button', { name: ASK_AI_FINDINGS }));
    expect(screen.getByText('AI Generate')).toBeInTheDocument();
    expect(screen.queryByText('AI Regenerate')).not.toBeInTheDocument();
  });
});

const makeBrief = (overrides: Partial<UseBriefReturn> = {}) =>
  ({ stage: 'outline', sections: [section], startResearch: vi.fn(), ...overrides }) as UseBriefReturn;

describe('StartResearchAction', () => {
  test('starts research on the owner outline', () => {
    const brief = makeBrief();
    render(<StartResearchAction brief={brief} readOnly={false} checkingFacts={false} />);

    fireEvent.click(screen.getByRole('button', { name: START_RESEARCH }));

    expect(brief.startResearch).toHaveBeenCalled();
  });

  test('opens Regenerate all instead, when the page offers it', () => {
    const brief = makeBrief();
    const onRegenerateAll = vi.fn();
    render(<StartResearchAction brief={brief} readOnly={false} checkingFacts={false} onRegenerateAll={onRegenerateAll} />);

    fireEvent.click(screen.getByRole('button', { name: START_RESEARCH }));

    expect(onRegenerateAll).toHaveBeenCalled();
    expect(brief.startResearch).not.toHaveBeenCalled();
  });

  test.each([
    ['there are no sections', { sections: [] }, false],
    ['facts are being checked', {}, true],
  ])('is disabled while %s', (_label, overrides, checkingFacts) => {
    render(<StartResearchAction brief={makeBrief(overrides)} readOnly={false} checkingFacts={checkingFacts} />);

    expect(screen.getByRole('button', { name: START_RESEARCH })).toBeDisabled();
  });

  test('is not shown to a viewer or past the outline', () => {
    const { container, rerender } = render(
      <StartResearchAction brief={makeBrief()} readOnly checkingFacts={false} />,
    );
    expect(container).toBeEmptyDOMElement();

    rerender(<StartResearchAction brief={makeBrief({ stage: 'done' })} readOnly={false} checkingFacts={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('FactCheckClaim', () => {
  beforeAll(() => {
    Object.defineProperties(HTMLDialogElement.prototype, {
      showModal: { configurable: true, value(this: HTMLDialogElement) { this.open = true; } },
      close: { configurable: true, value(this: HTMLDialogElement) { this.open = false; } },
    });
  });

  const mark: BriefFactCheckMark = {
    passage_id: 1,
    section_id: 'findings',
    section_title: 'Findings',
    passage: 'School attendance improved.',
    verdict: 'supported',
    verdict_label: 'Supported',
    explanation: 'The source reports higher attendance.',
    problems: [],
    citations: '1',
    quote_not_in_source: false,
  } as BriefFactCheckMark;

  test('shows nothing without a check or a selected claim', () => {
    const { container, rerender } = render(<FactCheckClaim />);
    expect(container).toBeEmptyDOMElement();

    rerender(<FactCheckClaim factCheck={{ selectedClaim: null } as UseBriefFactCheckReturn} />);
    expect(document.querySelector('.brief-claim-dialog')).toBeNull();
  });

  test('opens the selected claim and closes through the check', () => {
    const closeClaim = vi.fn();
    render(
      <FactCheckClaim factCheck={{ selectedClaim: mark, closeClaim, evidence: null } as unknown as UseBriefFactCheckReturn} />,
    );

    expect(screen.getByText('The source reports higher attendance.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close claim' }));
    expect(closeClaim).toHaveBeenCalled();
  });
});
