// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { NavigationSearchField } from '../NavigationSearchField';

afterEach(cleanup);
it('forwards ref keyboard aria and controlled changes', () => {
  const ref = createRef<HTMLInputElement>();
  const key = vi.fn();
  const change = vi.fn();
  render(
    <NavigationSearchField
      ref={ref}
      value=""
      onValueChange={change}
      label="Sections"
      placeholder="Search sections"
      status="2 matches"
      statusId="status"
      onKeyDown={key}
      aria-controls="hits"
      aria-activedescendant="hit"
      data-escape-clears=""
      data-testid="search"
      shortcutHint="/"
    />,
  );
  const input = screen.getByTestId('search');
  expect(ref.current).toBe(input);
  expect(input.getAttribute('aria-describedby')).toBe('status');
  expect(input.getAttribute('aria-controls')).toBe('hits');
  expect(input.getAttribute('aria-activedescendant')).toBe('hit');
  expect(input.hasAttribute('data-escape-clears')).toBe(true);
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(key).toHaveBeenCalledTimes(1);
  fireEvent.change(input, { target: { value: 'members' } });
  expect(change).toHaveBeenCalledWith('members');
  expect(screen.getByRole('status').textContent).toBe('2 matches');
});
