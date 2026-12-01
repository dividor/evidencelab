import React from 'react';
import {
  FieldBoostControls,
  KeywordBoostControl,
  MinChunkSizeControl,
  RecencyControls,
  RerankControl,
  SearchModeControl,
  SectionTypesSelector,
  WideSearchControls,
} from '../filters/SearchSettingsPanel';
import { BriefSearchSettingsValues } from './briefTypes';

type Change = (patch: Partial<BriefSearchSettingsValues>) => void;

/** The Filters dialog's "Search settings" tab: the Search page's own controls
 *  for the settings that change what research finds. */
export const SearchSettingsTab: React.FC<{
  settings: BriefSearchSettingsValues;
  onChange: Change;
  // The fields this library can boost (its filter fields).
  boostFields: string[];
}> = ({ settings: s, onChange, boostFields }) => (
  <div className="brief-settings-tab">
    <p className="brief-settings-intro">
      How every section&apos;s research searches the reports. These are the Search page&apos;s
      settings, kept with this brief.
    </p>
    <SearchModeControl denseWeight={s.denseWeight} onChange={(denseWeight) => onChange({ denseWeight })} />
    <KeywordBoostControl
      checked={s.keywordBoostShortQueries}
      onChange={(keywordBoostShortQueries) => onChange({ keywordBoostShortQueries })}
    />
    <RerankControl checked={s.rerank} onChange={(rerank) => onChange({ rerank })} />
    <RecencyControls
      recencyBoostEnabled={s.recencyBoost}
      onRecencyBoostToggle={(recencyBoost) => onChange({ recencyBoost })}
      recencyWeight={s.recencyWeight}
      onRecencyWeightChange={(recencyWeight) => onChange({ recencyWeight })}
      recencyScaleDays={s.recencyScaleDays}
      onRecencyScaleDaysChange={(recencyScaleDays) => onChange({ recencyScaleDays })}
    />
    <WideSearchControls
      wideSearch={s.wideSearch}
      onWideSearchToggle={(wideSearch) => onChange({ wideSearch })}
      wideGroupSize={s.wideGroupSize}
      onWideGroupSizeChange={(wideGroupSize) => onChange({ wideGroupSize })}
      wideLimit={s.wideLimit}
      onWideLimitChange={(wideLimit) => onChange({ wideLimit })}
    />
    <FieldBoostControls
      fieldBoostEnabled={s.fieldBoost}
      onFieldBoostToggle={(fieldBoost) => onChange({ fieldBoost })}
      fieldBoostFields={s.fieldBoostFields}
      onFieldBoostFieldsChange={(fieldBoostFields) => onChange({ fieldBoostFields })}
      availableBoostFields={boostFields}
    />
  </div>
);

/** The Filters dialog's "Content settings" tab: which parts of the reports
 *  research reads. */
export const ContentSettingsTab: React.FC<{
  settings: BriefSearchSettingsValues;
  onChange: Change;
}> = ({ settings: s, onChange }) => (
  <div className="brief-settings-tab">
    <p className="brief-settings-intro">
      Which parts of the reports every section&apos;s research reads.
    </p>
    <MinChunkSizeControl minChunkSize={s.minChunkSize} onChange={(minChunkSize) => onChange({ minChunkSize })} />
    <SectionTypesSelector
      sectionTypes={s.sectionTypes}
      onSectionTypesChange={(sectionTypes) => onChange({ sectionTypes })}
    />
  </div>
);
