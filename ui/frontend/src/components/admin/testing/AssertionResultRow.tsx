import React, { useState } from 'react';
import type { AssertionResult, TestResult } from '../../../types/testing';
import { judgeCriterionName } from './assertionSpecs';
import GeneratedSection, { AssertionEvidence } from './GeneratedSection';
import RepetitionEvidence from './RepetitionEvidence';
import { formatScore } from './testingFormat';

const briefCheckLabels: Record<string, string> = {
  brief_relevance: 'Relevance to the template and section', brief_factual: 'Factual support from citations', brief_voice: 'Selected voice and tone profile', brief_writing: 'Writing quality', brief_paragraphs: 'One-sentence paragraphs',
  brief_intro_scope: 'Introduction scope', brief_length: 'Word count', brief_structure: 'Format and citations', brief_overlap: 'Cross-section repetition',
};

const expectationName = (result: AssertionResult) => result.type === 'llm_judge' || result.type === 'brief_writing'
    ? judgeCriterionName(result.type, result.rubric, result.label)
    : result.label || briefCheckLabels[result.type] || result.type.replace(/_/g, ' ');

function ungradedStatus(result: AssertionResult, brief: boolean) {
  if (result.not_run) return 'Not graded';
  if (result.error && brief) return result.claim_grades?.length ? 'Claim grading error' : 'Section grading error';
  if (result.error) return 'Grading error';
  return result.applicable === false ? 'Not applicable' : '';
}

function RelevanceAssessment({ result }: { result: AssertionResult }) {
  if (!result.relevance) return <details><summary>Original assessment</summary><p>{result.message}</p></details>;
  const { negatives, positives } = result.relevance;
  return <>
    <p><strong>Negatives:</strong> {negatives.length === 0 && 'None.'}</p>
    {negatives.map((item, index) => <p key={index}>{item}</p>)}
    <details><summary>Positives:</summary>
      {positives.length ? positives.map((item, index) => <p key={index}>{item}</p>) : <p>None recorded.</p>}
    </details>
  </>;
}

type ResultProps = { result: AssertionResult; testResult: Pick<TestResult, 'actual_output' | 'brief_evidence'> };

function showsSectionWithClaims(result: AssertionResult) {
  return ['brief_writing', 'brief_paragraphs', 'brief_structure'].includes(result.type)
    || (result.type === 'llm_judge' && expectationName(result) === 'Paragraph development and flow');
}

function BriefAssessment({ result, testResult }: ResultProps) {
  if (result.type === 'brief_overlap') return <RepetitionEvidence check={result} output={testResult.actual_output!} />;
  if (result.type === 'brief_relevance' || result.relevance || result.label === briefCheckLabels.brief_relevance) return <>
    <RelevanceAssessment result={result} />
    <GeneratedSection result={testResult} label="Section text and references" />
  </>;
  if (result.type === 'brief_length') return <>
    <p className="testing-assertion-result-message">{result.message}</p>
    <GeneratedSection result={testResult} label="Section text and references" />
  </>;
  const evidence = <AssertionEvidence assessment={result} result={testResult} />;
  if (result.factual_support || result.type === 'brief_factual') return <>
    {evidence}
    {result.message && (testResult.brief_evidence && !result.error
      ? <details><summary>Original section assessment</summary><p>{result.message}</p></details>
      : <p>{result.message}</p>)}
  </>;
  return <>
    <p className="testing-assertion-result-message">{result.message}</p>
    {showsSectionWithClaims(result) && <GeneratedSection result={testResult} label="Section text and references" />}
    {evidence}
  </>;
}

/** The pill, the check's name and its score. A check that could not be graded gets an error pill. */
function ResultHeading({ result, label, status }: { result: AssertionResult; label: string; status: string }) {
  const outcome = result.passed ? 'pass' : 'fail';
  return <>
    <span className={`testing-badge testing-badge-${result.error ? 'error' : outcome}`}>{result.error ? 'error' : status || outcome}</span>
    <span className="testing-assertion-result-type">{label}</span>
    {result.error && <span className="testing-assertion-result-score">{status}</span>}
    {result.score !== undefined && <span className="testing-assertion-result-score">score: {formatScore(result.score)}</span>}
  </>;
}

/** What went wrong underneath, for whoever looks into it: closed until asked for. */
function ErrorDetails({ result }: { result: AssertionResult }) {
  if (!result.error || !result.error_detail) return null;
  return <details><summary>Error details</summary><pre className="testing-pre testing-pre-scroll">{result.error_detail}</pre></details>;
}

function Prompts({ result }: { result: AssertionResult }) {
  return <>
    {result.rubric && <details><summary>Grading criterion</summary><div>{result.rubric}</div></details>}
    {result.judge_prompt && <details><summary>Full prompt sent to the LLM</summary><pre className="testing-pre testing-pre-scroll">{result.judge_prompt}</pre></details>}
  </>;
}

const isBrief = (testResult: ResultProps['testResult']) => testResult.actual_output?.capability === 'brief';

/** Whether the row has section text or claims to open. */
function opens({ result, testResult }: ResultProps) {
  if (result.claim_grades?.length) return true;
  return isBrief(testResult) && (result.type === 'brief_length' || showsSectionWithClaims(result));
}

const AssertionResultRow: React.FC<ResultProps> = ({ result, testResult }) => {
  const [open, setOpen] = useState(false);
  const label = expectationName(result);
  const status = ungradedStatus(result, isBrief(testResult));
  const expandable = opens({ result, testResult });
  if (status && !result.error && !expandable) return <div className="testing-assertion-result">
    <strong>{label}</strong> <span>{status}</span><p>{result.message}</p>
  </div>;
  const heading = <ResultHeading result={result} label={label} status={status} />;
  // A check that could not be graded keeps its row: the pill, why it could
  // not be graded, and the error itself.
  if (!isBrief(testResult) || (result.error && !expandable)) return <div className="testing-assertion-result">
    {heading}
    <p className="testing-assertion-result-message">{result.message}</p>
    <ErrorDetails result={result} />
    <Prompts result={result} />
  </div>;
  const profile = (testResult.actual_output!.assignment as { voice_profile?: { name: string; instructions: string } } | undefined)?.voice_profile;
  return (
    <details className="testing-assertion-result testing-brief-assertion" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary><span className="testing-disclosure-arrow" aria-hidden="true" />{heading}</summary>
      {open && <div className="testing-assertion-body">
        {result.type === 'brief_voice' && profile && <div><strong>{profile.name}</strong><p>{profile.instructions}</p></div>}
        <BriefAssessment result={result} testResult={testResult} />
        <ErrorDetails result={result} />
        <Prompts result={result} />
      </div>}
    </details>
  );
};

export default AssertionResultRow;
