import React from 'react';
import { ADMIN_TAB_CONTENT, adminTabFor } from '../components/admin/AdminPanel';
import ActivityManager from '../components/admin/ActivityManager';
import BriefTestingManager from '../components/admin/BriefTestingManager';
import GroupSettingsManager from '../components/admin/GroupSettingsManager';
import TocValidatorManager from '../components/admin/TocValidatorManager';
import UserManager from '../components/admin/UserManager';

vi.mock('../config', () => ({ __esModule: true, default: '/api', USER_MODULE: true }));

const SAVED_BRIEFS = 'testing-brief';
const PAGES = ['users', 'groups', 'group-settings', 'ratings', 'activity', 'llm-usage', 'mcp-audit',
  'api-keys', 'testing', SAVED_BRIEFS, 'toc-validator'];

const onResultClick = vi.fn();
const PROPS = {
  dataSource: 'uneg',
  modelCombo: 'Fast',
  dataSourceConfig: undefined,
  assistantModelConfig: null,
  onResultClick,
};

describe('AdminPanel: adminTabFor', () => {
  test.each(PAGES)('the %s page opens its own tab', (page) => {
    expect(adminTabFor(page)).toBe(page);
  });

  test.each([null, undefined, '', 'no-such-page'])('%j opens Users', (page) => {
    expect(adminTabFor(page)).toBe('users');
  });
});

describe('AdminPanel: ADMIN_TAB_CONTENT', () => {
  test('every admin page has its content', () => {
    expect(Object.keys(ADMIN_TAB_CONTENT).sort()).toEqual([...PAGES].sort());
  });

  test('pages without settings show their manager', () => {
    expect(ADMIN_TAB_CONTENT.users(PROPS).type).toBe(UserManager);
    expect(ADMIN_TAB_CONTENT.activity(PROPS).type).toBe(ActivityManager);
  });

  test('Group Settings gets the assistant model', () => {
    const element = ADMIN_TAB_CONTENT['group-settings'](PROPS) as React.ReactElement<{ assistantModelConfig: unknown }>;

    expect(element.type).toBe(GroupSettingsManager);
    expect(element.props).toEqual({ assistantModelConfig: null });
  });

  test('Saved Briefs gets the data source, model combo and document opener', () => {
    const element = ADMIN_TAB_CONTENT[SAVED_BRIEFS](PROPS);

    expect(element.type).toBe(BriefTestingManager);
    expect(element.props).toEqual({ dataSource: 'uneg', modelCombo: 'Fast', onResultClick });
  });

  test('the TOC Validator gets the data source and its configuration', () => {
    const element = ADMIN_TAB_CONTENT['toc-validator'](PROPS);

    expect(element.type).toBe(TocValidatorManager);
    expect(element.props).toEqual({ dataSource: 'uneg', dataSourceConfig: undefined });
  });
});
