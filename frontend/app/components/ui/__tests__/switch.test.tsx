// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Switch } from '../switch';

describe('Switch', () => {
  it('marks off with an error-toned border and on with a success fill', () => {
    render(<Switch aria-label="Feature" />);
    const control = screen.getByRole('switch');
    expect(control).toHaveAttribute('data-state', 'unchecked');
    expect(control.className).toContain('data-[state=unchecked]:border-error');

    fireEvent.click(control);
    expect(control).toHaveAttribute('data-state', 'checked');
    expect(control.className).toContain('data-[state=checked]:bg-success');
  });
});
