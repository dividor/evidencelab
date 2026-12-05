import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import GroupSettingsManager from '../components/admin/GroupSettingsManager';

vi.mock('axios');
vi.mock('../config', () => ({ __esModule: true, default: '/api' }));

const NOVA_2_LITE = 'nova-2-lite';

test('loads and saves Assistant overrides independently of the AI Summary prompt', async () => {
  const mocked = axios as Mocked<typeof axios>;
  const summary_prompt = 'Existing AI Summary instructions.';
  const group = {
    id: 'oev', name: 'OEV', is_default: true, member_count: 1, datasource_keys: [],
    search_settings: {
      rerank: true,
      assistant: { answerPrompt: 'Saved Assistant instructions.', searchesPerStream: 2 },
    },
    summary_prompt,
  };
  mocked.get.mockImplementation(async url => (
    url.endsWith('/config/llms')
      ? { data: [{ name: NOVA_2_LITE, supports_temperature: true }] }
      : url.endsWith('/groups/assistant-defaults')
        ? { data: { searches: 4, planningInstructions: 'Find gaps in the evidence.', answerInstructions: 'Synthesize the evidence.', deepResearchByDefault: false, citationCheck: true } }
        : { data: [group] }
  ));
  mocked.patch.mockResolvedValue({ data: group });

  render(<GroupSettingsManager assistantModelConfig={{
    model: NOVA_2_LITE, temperature: 0, max_tokens: 4000, chunk_overlap: 0, chunk_tokens_ratio: 1,
  }} />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Assistant', exact: true }));
  expect(screen.getByLabelText('Assistant searches per stream')).toHaveValue(2);
  await screen.findByRole('option', { name: NOVA_2_LITE });
  const assistantPanel = within(screen.getByRole('tabpanel', { name: 'Assistant' }));
  expect(assistantPanel.getByRole('option', { name: 'On (default)' })).toHaveValue('');
  fireEvent.change(assistantPanel.getByLabelText('Automatic citation check'), { target: { value: 'false' } });
  const planning = screen.getByLabelText('Planning prompt');
  const answer = screen.getByLabelText('Answer prompt');
  expect(planning).toHaveValue('Find gaps in the evidence.');
  expect(answer).toHaveValue('Saved Assistant instructions.\n\nSynthesize the evidence.');
  fireEvent.click(screen.getByRole('button', { name: 'Reset answer prompt to default' }));
  expect(answer).toHaveValue(`${summary_prompt}\n\nSynthesize the evidence.`);
  expect(screen.getByRole('button', { name: 'Reset answer prompt to default' })).toBeDisabled();
  expect(screen.getByLabelText('Response variability')).toHaveAttribute('placeholder', '0 (default)');
  expect(screen.getByLabelText('Maximum output tokens')).toHaveAttribute('placeholder', '4000 (default)');
  expect(screen.getByLabelText('Assistant searches for a focused question')).toHaveAttribute('placeholder', '4 (default)');
  expect(screen.getByRole('option', { name: 'nova-2-lite (default)' })).toHaveValue('');
  const controls = {
    Model: NOVA_2_LITE,
    'Response variability': '0.2',
    'Maximum output tokens': '2500',
    'Starting research mode': 'deep',
    'Planning prompt': 'Verify the reported coverage.',
    'Answer prompt': 'Separate findings by country.',
    'Deep Research searches per stream': '5',
  };
  Object.entries(controls).forEach(([label, value]) => {
    fireEvent.change(screen.getByLabelText(label, { exact: true }), { target: { value } });
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save Settings' }));

  await waitFor(() => expect(mocked.patch).toHaveBeenCalledWith('/api/groups/oev', {
    summary_prompt,
    search_settings: {
      rerank: true,
      assistant: {
        model: NOVA_2_LITE, temperature: 0.2, maxTokens: 2500, deepResearchByDefault: true,
        citationCheck: false,
        planningInstructions: 'Verify the reported coverage.', answerInstructions: 'Separate findings by country.',
        searchesPerStream: 2, deepSearchesPerStream: 5,
      },
    },
  }));
});

test('shows the default planning prompt of the model the group would use', async () => {
  const mocked = axios as Mocked<typeof axios>;
  const tunedModel = 'gpt-5.4-mini';
  const builtInPlan = 'Built-in planning instructions.';
  const tunedPlan = 'Planning instructions from config.json.';
  const group = {
    id: 'oev', name: 'OEV', is_default: true, member_count: 1, datasource_keys: [],
    search_settings: {}, summary_prompt: '',
  };
  mocked.get.mockImplementation(async (url, options) => (
    url.endsWith('/config/llms')
      ? { data: [NOVA_2_LITE, tunedModel].map(name => ({ name, supports_temperature: true })) }
      : url.endsWith('/groups/assistant-defaults')
        ? { data: { planningInstructions: options?.params?.model === tunedModel ? tunedPlan : builtInPlan } }
        : { data: [group] }
  ));

  render(<GroupSettingsManager assistantModelConfig={{
    model: NOVA_2_LITE, temperature: 0, max_tokens: 4000, chunk_overlap: 0, chunk_tokens_ratio: 1,
  }} />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Assistant', exact: true }));
  await screen.findByRole('option', { name: tunedModel });
  const planning = screen.getByLabelText('Planning prompt');
  await waitFor(() => expect(planning).toHaveValue(builtInPlan));
  expect(mocked.get).toHaveBeenCalledWith('/api/groups/assistant-defaults', { params: { model: NOVA_2_LITE } });

  fireEvent.change(screen.getByLabelText('Model', { exact: true }), { target: { value: tunedModel } });

  await waitFor(() => expect(planning).toHaveValue(tunedPlan));
  expect(mocked.get).toHaveBeenCalledWith('/api/groups/assistant-defaults', { params: { model: tunedModel } });
  expect(screen.getByRole('button', { name: 'Reset planning prompt to default' })).toBeDisabled();
});
