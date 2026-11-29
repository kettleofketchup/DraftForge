// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import * as React from 'react';
import { describe, expect, it } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { CancelButton } from '../CancelButton';
import { ConfirmButton } from '../ConfirmButton';
import { DestructiveButton } from '../DestructiveButton';
import { SecondaryButton } from '../SecondaryButton';

// A row that selects itself on pointerdown and only then passes `hotkey`
// must not remount the button's label mid-click: the browser drops a click
// whose pointerdown target left the DOM.

type HotkeyButton = React.ComponentType<{
  hotkey?: string;
  children?: React.ReactNode;
}>;

const WRAPPERS: Array<[string, HotkeyButton]> = [
  ['SecondaryButton', SecondaryButton],
  ['DestructiveButton', DestructiveButton],
  ['ConfirmButton', ConfirmButton],
  ['CancelButton', CancelButton],
];

function ui(Comp: HotkeyButton, hotkey: string | undefined): React.ReactNode {
  return (
    <TooltipProvider>
      <Comp hotkey={hotkey}>
        <svg data-testid="icon" />
        <span data-testid="label">Go</span>
      </Comp>
    </TooltipProvider>
  );
}

describe('hotkey toggling keeps the label mounted', () => {
  for (const [name, Comp] of WRAPPERS) {
    it(name, () => {
      const { rerender } = render(ui(Comp, undefined));
      const label = screen.getByTestId('label');
      const icon = screen.getByTestId('icon');

      rerender(ui(Comp, '1'));
      expect(screen.getByRole('button').textContent).toContain('1');
      expect(screen.getByTestId('label')).toBe(label);
      expect(screen.getByTestId('icon')).toBe(icon);

      rerender(ui(Comp, undefined));
      expect(screen.getByRole('button').textContent).not.toContain('1');
      expect(screen.getByTestId('label')).toBe(label);
      expect(screen.getByTestId('icon')).toBe(icon);
    });
  }
});

describe('asChild with a hotkey', () => {
  function link(hotkey: string | undefined): React.ReactNode {
    return (
      <TooltipProvider>
        <SecondaryButton asChild hotkey={hotkey}>
          <a href="/somewhere">
            <span data-testid="label">Open</span>
          </a>
        </SecondaryButton>
      </TooltipProvider>
    );
  }

  it('renders the child element, puts the badge inside it, and keeps the label', () => {
    const { rerender } = render(link(undefined));
    const anchor = screen.getByRole('link');
    const label = screen.getByTestId('label');
    expect(anchor.getAttribute('href')).toBe('/somewhere');
    expect(anchor.getAttribute('data-slot')).toBe('button');

    rerender(link('3'));
    expect(screen.getByRole('link')).toBe(anchor);
    expect(anchor.textContent).toContain('3');
    expect(screen.getByTestId('label')).toBe(label);

    rerender(link(undefined));
    expect(anchor.textContent).not.toContain('3');
    expect(screen.getByTestId('label')).toBe(label);
  });
});
