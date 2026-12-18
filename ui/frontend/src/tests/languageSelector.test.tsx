import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { LanguageSelector } from '../components/LanguageSelector';

const picker = () => screen.getByRole('combobox', { name: 'Language' });

describe('LanguageSelector', () => {
  test('shows the selected language and reports a new choice', () => {
    const onChange = vi.fn();
    render(<LanguageSelector value="fr" isTranslating={false} onChange={onChange} />);

    expect(picker()).toHaveValue('fr');
    fireEvent.change(picker(), { target: { value: 'es' } });

    expect(onChange).toHaveBeenCalledWith('es');
  });

  test('covers the dropdown with the language being fetched while translating', () => {
    const { container } = render(
      <LanguageSelector value="sw" isTranslating translatingLang="sw" onChange={vi.fn()} />,
    );

    const overlay = container.querySelector('.translating-dropdown') as HTMLElement;
    expect(overlay).toHaveTextContent('Swahili');
    expect(container.querySelector('select')).not.toBeVisible();
  });

  test('has no overlay when nothing is being translated', () => {
    const { container } = render(
      <LanguageSelector value="en" isTranslating={false} onChange={vi.fn()} />,
    );

    expect(container.querySelector('.translating-dropdown')).toBeNull();
    expect(picker()).toBeVisible();
  });

  test('tells its owner when the list is about to open', () => {
    const onOpen = vi.fn();
    render(<LanguageSelector value="en" isTranslating={false} onChange={vi.fn()} onOpen={onOpen} />);

    fireEvent.pointerDown(picker());
    fireEvent.keyDown(picker(), { key: 'ArrowDown' });

    expect(onOpen).toHaveBeenCalledTimes(2);
  });

  test('a click on it does not reach the card around it', () => {
    const onCardClick = vi.fn();
    render(
      <div onClick={onCardClick}>
        <LanguageSelector value="en" isTranslating={false} onChange={vi.fn()} />
      </div>,
    );

    fireEvent.click(picker());

    expect(onCardClick).not.toHaveBeenCalled();
  });
});
