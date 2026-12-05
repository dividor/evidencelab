import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';

vi.mock('react-markdown', async () => {
  const React = await vi.importActual<typeof import('react')>('react');
  return {
    __esModule: true,
    default: ({ children }: { children: React.ReactNode }) =>
      React.createElement('div', { 'data-testid': 'markdown' }, children),
  };
});
vi.mock('remark-gfm', () => ({
  __esModule: true,
  default: () => {},
}));

// Mock the stream utility so it doesn't try to fetch
vi.mock('../utils/assistantStream', () => ({
  streamAssistantChat: vi.fn(),
}));

// Mock useAuth hook
vi.mock('../hooks/useAuth', () => ({
  useAuth: () => ({ user: null, loading: false }),
}));

import { AssistantTab } from '../components/assistant/AssistantTab';
import { streamAssistantChat } from '../utils/assistantStream';

// JSDOM doesn't implement scrollIntoView
beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

const WHAT_ARE_THE_KEY_FINDINGS = 'what are the key findings on food security?';
const SEND_MESSAGE = 'Send message';
const HOW_WERE_CASH_TRANSFERS_DELIVERED = 'How were cash transfers delivered?';

describe('AssistantTab', () => {
  test('renders welcome screen when no messages', () => {
    render(<AssistantTab dataSource="test-collection" />);
    expect(screen.getByText('Research Assistant')).toBeInTheDocument();
    expect(screen.getByText(/Ask questions about the documents/)).toBeInTheDocument();
  });

  test('renders example query buttons', () => {
    const examples = [
      WHAT_ARE_THE_KEY_FINDINGS,
      'summarize the main recommendations',
      'what progress has been made on gender equality?',
    ];
    render(<AssistantTab dataSource="test-collection" exampleQueries={examples} />);
    expect(screen.getByText(/key findings on food security/i)).toBeInTheDocument();
    expect(screen.getByText(/Summarize the main recommendations/i)).toBeInTheDocument();
    expect(screen.getByText(/gender equality/i)).toBeInTheDocument();
  });

  test('clicking example button sets input value', () => {
    const examples = [
      WHAT_ARE_THE_KEY_FINDINGS,
      'summarize the main recommendations',
      'what progress has been made on gender equality?',
    ];
    const { container } = render(<AssistantTab dataSource="test-collection" exampleQueries={examples} />);

    const exampleBtn = screen.getByText(/key findings on food security/i);
    fireEvent.click(exampleBtn);

    // submitQuery is called directly on click, which adds the query as a user message
    // and clears the input. Verify the user message appears instead.
    expect(screen.getByText(WHAT_ARE_THE_KEY_FINDINGS)).toBeInTheDocument();
  });

  test('waits for research settings before accepting a question', () => {
    const stream = vi.mocked(streamAssistantChat);
    stream.mockClear();
    const props = { dataSource: 'test-collection', exampleQueries: ['Compare the two designs'] };
    const { rerender } = render(<AssistantTab {...props} modelsReady={false} />);
    const example = screen.getByRole('button', { name: 'Compare the two designs' });
    expect(example).toBeDisabled();
    expect(screen.getByPlaceholderText('Loading research settings…')).toBeDisabled();
    fireEvent.click(example);
    expect(stream).not.toHaveBeenCalled();

    rerender(<AssistantTab {...props} modelsReady />);
    expect(screen.getByRole('textbox')).toBeEnabled();
    fireEvent.click(example);
    expect(stream).toHaveBeenCalledTimes(1);
  });

  test('renders chat input', () => {
    const { container } = render(<AssistantTab dataSource="test-collection" />);
    expect(container.querySelector('.chat-input-textarea')).toBeInTheDocument();
  });

  test('renders send button', () => {
    render(<AssistantTab dataSource="test-collection" />);
    expect(screen.getByLabelText(SEND_MESSAGE)).toBeInTheDocument();
  });

  test('send button is disabled when input is empty', () => {
    render(<AssistantTab dataSource="test-collection" />);
    const sendBtn = screen.getByLabelText(SEND_MESSAGE);
    expect(sendBtn).toBeDisabled();
  });

  test('send button enables when input has text', () => {
    const { container } = render(<AssistantTab dataSource="test-collection" />);

    const textarea = container.querySelector('.chat-input-textarea') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'My question' } });

    const sendBtn = screen.getByLabelText(SEND_MESSAGE);
    expect(sendBtn).not.toBeDisabled();
  });

  test('preserves a question for manual resend after a gateway error', async () => {
    const stream = vi.mocked(streamAssistantChat);
    stream.mockClear();
    stream.mockImplementationOnce(async ({ handlers }) => {
      handlers.onError('Try sending your question again.', true);
    });
    render(<AssistantTab dataSource="test-collection" />);
    const input = screen.getByRole('textbox');
    const send = screen.getByRole('button', { name: SEND_MESSAGE });
    fireEvent.change(input, { target: { value: HOW_WERE_CASH_TRANSFERS_DELIVERED } });
    fireEvent.click(send);

    expect(await screen.findByRole('alert')).toHaveTextContent('Try sending your question again.');
    expect(input).toHaveValue(HOW_WERE_CASH_TRANSFERS_DELIVERED);
    expect(send).toBeEnabled();
    expect(stream).toHaveBeenCalledTimes(1);

    fireEvent.click(send);
    expect(stream).toHaveBeenCalledTimes(2);
    expect(stream).toHaveBeenLastCalledWith(expect.objectContaining({
      query: HOW_WERE_CASH_TRANSFERS_DELIVERED,
      conversationHistory: undefined,
    }));
  });

  test('does not show sidebar when user is not authenticated', () => {
    const { container } = render(<AssistantTab dataSource="test-collection" />);
    expect(container.querySelector('.thread-sidebar')).not.toBeInTheDocument();
  });

  test('renders assistant container', () => {
    const { container } = render(<AssistantTab dataSource="test-collection" />);
    expect(container.querySelector('.assistant-container')).toBeInTheDocument();
  });

  test('renders chat area', () => {
    const { container } = render(<AssistantTab dataSource="test-collection" />);
    expect(container.querySelector('.assistant-chat-area')).toBeInTheDocument();
  });
});
