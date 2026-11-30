import React, { useEffect, useState } from 'react';
import axios from 'axios';
import API_BASE_URL from '../../config';
import { WanderingSpinner } from '../WanderingSpinner';

/** One Brief writing rule, as GET /groups/brief-rules lists it. */
export interface BriefRule {
  key: string;
  group: string;
  name: string;
  whenOn: string;
  whenOff: string;
  needs: string | null;
  // A rule kept in its own group setting (the citation check).
  setting: string | null;
}

interface Props {
  /** The group's stored choices: rule key -> on or off. A missing rule is on. */
  value: Record<string, boolean>;
  onChange: (value: Record<string, boolean>) => void;
  citationCheck?: boolean;
  citationCheckDefault?: boolean;
  onCitationCheckChange: (value: boolean | undefined) => void;
}

/** Group Settings > Brief: the writer's rules, each with an on/off switch. */
export const BriefRulesSetting: React.FC<Props> = ({
  value, onChange, citationCheck, citationCheckDefault, onCitationCheckChange,
}) => {
  const [rules, setRules] = useState<BriefRule[] | null>(null);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    axios.get<BriefRule[]>(`${API_BASE_URL}/groups/brief-rules`)
      .then(({ data }) => { if (!cancelled) setRules(data); })
      .catch(() => { if (!cancelled) setLoadError(true); });
    return () => { cancelled = true; };
  }, []);

  if (loadError) return <p role="alert">Could not load the Brief writing rules.</p>;
  if (!rules) return <WanderingSpinner compact label="Loading the Brief writing rules" />;

  const isOn = (rule: BriefRule): boolean => (rule.setting
    ? citationCheck ?? citationCheckDefault ?? true
    : value[rule.key] ?? true);
  const byKey = new Map(rules.map((rule) => [rule.key, rule]));
  const setAll = (on: boolean) => {
    onChange(Object.fromEntries(rules.filter((r) => !r.setting).map((r) => [r.key, on])));
    onCitationCheckChange(on);
  };
  const toggle = (rule: BriefRule, on: boolean) => {
    if (rule.setting) onCitationCheckChange(on);
    else onChange({ ...value, [rule.key]: on });
  };
  const onCount = rules.filter(isOn).length;
  const groups = Array.from(new Set(rules.map((rule) => rule.group)));

  return (
    <div className="brief-rules">
      <h4 className="brief-rules-title">Writing rules</h4>
      <div className="brief-rules-how">
        <p className="brief-rules-how-title">How a Brief section is written</p>
        <ol>
          <li>The Brief searches the library for passages about the section&apos;s heading and
            prompts.</li>
          <li>A model call picks the useful sentences from each passage.</li>
          <li>The <strong>writer</strong> drafts the section from those sentences and cites each
            one. The writer is the language model chosen for Brief on the LLMs tab.</li>
          <li>The Brief removes sentences that fail its checks: no citation, a repeat, or a
            finding its passage does not support.</li>
          <li>A review compares the draft with the author&apos;s prompts and can ask the writer
            for one rewrite.</li>
          <li>The section is cut or lengthened to its word target.</li>
        </ol>
      </div>
      <p className="admin-group-settings-description">
        The rules below control these steps, in the same order. A rule nobody switched off is on.
        Switching off a rule that checks sources can let unsupported sentences into a brief.
      </p>
      <div className="brief-rules-summary">
        <span>{onCount} of {rules.length} rules are on</span>
        <button type="button" className="btn-sm" onClick={() => setAll(true)}
          disabled={onCount === rules.length}>Activate all</button>
        <button type="button" className="btn-sm" onClick={() => setAll(false)}
          disabled={onCount === 0}>Deactivate all</button>
      </div>
      {groups.map((group) => (
        <fieldset key={group} className="brief-rules-group">
          <legend>{group}</legend>
          {rules.filter((rule) => rule.group === group).map((rule) => {
            const needed = rule.needs ? byKey.get(rule.needs) : undefined;
            const blocked = needed !== undefined && !isOn(needed);
            const on = isOn(rule);
            const id = `brief-rule-${rule.key}`;
            return (
              <div key={rule.key} className="brief-rule">
                <input id={id} type="checkbox" checked={on}
                  onChange={(event) => toggle(rule, event.currentTarget.checked)}
                  aria-describedby={`${id}-help`} />
                <div>
                  <label htmlFor={id} className="brief-rule-name">{rule.name}</label>
                  <span id={`${id}-help`} className="group-llm-choice-hint">
                    {on ? rule.whenOn : `Off: ${rule.whenOff}`}
                    {blocked && needed && ` This rule only runs while "${needed.name}" is on.`}
                  </span>
                </div>
              </div>
            );
          })}
        </fieldset>
      ))}
    </div>
  );
};
