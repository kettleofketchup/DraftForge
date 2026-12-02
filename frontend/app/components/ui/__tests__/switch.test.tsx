// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Switch } from '../switch';

describe('Switch', () => {
  it('marks the off state with an error-toned border so it reads on dark surfaces', () => {
    render(<Switch aria-label="Feature" />);
    const control = screen.getByRole('switch');
    expect(control).toHaveAttribute('data-state', 'unchecked');
    expect(control.className).toContain('data-[state=unchecked]:border-error');

    fireEvent.click(control);
    expect(control).toHaveAttribute('data-state', 'checked');
    expect(control.className).toContain('data-[state=checked]:bg-primary');
  });
});
