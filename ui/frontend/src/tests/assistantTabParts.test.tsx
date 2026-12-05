import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { AssistantWelcome, ChatFooterLinks } from '../components/assistant/AssistantTabParts';

const CHAT_HISTORY = 'Chat history';
const NEW_CHAT = 'New chat';

describe('AssistantWelcome', () => {
  test('offers each example, capitalised, and asks it when clicked', () => {
    const onExample = vi.fn();
    render(<AssistantWelcome exampleQueries={['school meals in Kenya']} modelsReady onExample={onExample} />);

    fireEvent.click(screen.getByRole('button', { name: 'School meals in Kenya' }));

    expect(onExample).toHaveBeenCalledWith('school meals in Kenya');
  });

  test('examples wait for the research settings to load', () => {
    render(<AssistantWelcome exampleQueries={['cash transfers']} modelsReady={false} onExample={vi.fn()} />);

    expect(screen.getByRole('button', { name: 'Cash transfers' })).toBeDisabled();
  });

  test.each([undefined, []])('without examples (%j) there is no Try list', (exampleQueries) => {
    render(<AssistantWelcome exampleQueries={exampleQueries} modelsReady onExample={vi.fn()} />);

    expect(screen.getByRole('heading', { name: 'Research Assistant' })).toBeInTheDocument();
    expect(screen.queryByText('Try:')).not.toBeInTheDocument();
  });
});

describe('ChatFooterLinks', () => {
  const toggle = <span>Deep research toggle</span>;

  test('an anonymous user gets only the deep research toggle', () => {
    render(<ChatFooterLinks isAuthenticated={false} deepResearchToggle={toggle} hasMessages
      onToggleHistory={vi.fn()} onNewChat={vi.fn()} />);

    expect(screen.getByText('Deep research toggle')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: CHAT_HISTORY })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: NEW_CHAT })).not.toBeInTheDocument();
  });

  test('a signed-in user gets the chat history, and New chat once there are messages', () => {
    const onToggleHistory = vi.fn();
    const onNewChat = vi.fn();
    const { rerender } = render(<ChatFooterLinks isAuthenticated deepResearchToggle={toggle} hasMessages={false}
      onToggleHistory={onToggleHistory} onNewChat={onNewChat} />);

    fireEvent.click(screen.getByRole('button', { name: CHAT_HISTORY }));
    expect(onToggleHistory).toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: NEW_CHAT })).not.toBeInTheDocument();

    rerender(<ChatFooterLinks isAuthenticated deepResearchToggle={toggle} hasMessages
      onToggleHistory={onToggleHistory} onNewChat={onNewChat} />);
    fireEvent.click(screen.getByRole('button', { name: NEW_CHAT }));
    expect(onNewChat).toHaveBeenCalled();
  });
});
