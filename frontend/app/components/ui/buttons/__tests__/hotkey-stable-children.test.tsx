// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import * as React from 'react';
import { describe, expect, it } from 'vitest';
import { Button } from '~/components/ui/button';
import { CancelButton } from '../CancelButton';
import { ConfirmButton } from '../ConfirmButton';
import { DestructiveButton } from '../DestructiveButton';
import { PrimaryButton } from '../PrimaryButton';
import { SecondaryButton } from '../SecondaryButton';

// A row that selects itself on pointerdown and only then passes `hotkey`
// must not remount the button's label mid-click: the browser drops a click
// whose pointerdown target left the DOM.

type HotkeyButton = React.ComponentType<{
  hotkey?: string;
  hotkeyTooltip?: string | null;
  title?: string;
  children?: React.ReactNode;
}>;

const WRAPPERS: Array<[string, HotkeyButton]> = [
  ['Button', Button],
  ['PrimaryButton', PrimaryButton],
  ['SecondaryButton', SecondaryButton],
  ['DestructiveButton', DestructiveButton],
  ['ConfirmButton', ConfirmButton],
  ['CancelButton', CancelButton],
];

function ui(Comp: HotkeyButton, hotkey: string | undefined): React.ReactNode {
  return (
    <Comp hotkey={hotkey}>
      <svg data-testid="icon" />
      <span data-testid="label">Go</span>
    </Comp>
  );
}

describe('hotkey toggling keeps the label mounted', () => {
  for (const [name, Comp] of WRAPPERS) {
    it(name, () => {
      const { rerender } = render(ui(Comp, undefined));
      const button = screen.getByRole('button');
      const label = screen.getByTestId('label');
      const icon = screen.getByTestId('icon');
      expect(button.hasAttribute('data-hotkey')).toBe(false);

      rerender(ui(Comp, '1'));
      expect(button.getAttribute('data-hotkey')).toBe('1');
      expect(screen.getByTestId('label')).toBe(label);
      expect(screen.getByTestId('icon')).toBe(icon);

      rerender(ui(Comp, undefined));
      expect(button.hasAttribute('data-hotkey')).toBe(false);
      expect(screen.getByTestId('label')).toBe(label);
      expect(screen.getByTestId('icon')).toBe(icon);
    });
  }
});

describe('hotkey hint and semantics', () => {
  it('sets aria-keyshortcuts and a default title hint', () => {
    render(<PrimaryButton hotkey="1">Go</PrimaryButton>);
    const button = screen.getByRole('button', { name: 'Go' });
    expect(button.getAttribute('aria-keyshortcuts')).toBe('1');
    expect(button.getAttribute('title')).toBe('Press 1 for keyboard shortcut');
    expect(button.className).toContain('relative');
  });

  it('maps display glyphs to key names', () => {
    render(
      <>
        <ConfirmButton hotkey="↵">Confirm</ConfirmButton>
        <CancelButton hotkey="⌫">Cancel</CancelButton>
      </>,
    );
    expect(
      screen
        .getByRole('button', { name: 'Confirm' })
        .getAttribute('aria-keyshortcuts'),
    ).toBe('Enter');
    expect(
      screen
        .getByRole('button', { name: 'Cancel' })
        .getAttribute('aria-keyshortcuts'),
    ).toBe('Backspace');
  });

  it('uses hotkeyTooltip, drops the hint for null, and lets a caller title win', () => {
    render(
      <>
        <SecondaryButton hotkey="1" hotkeyTooltip="Press 1 to approve">
          Custom
        </SecondaryButton>
        <SecondaryButton hotkey="2" hotkeyTooltip={null}>
          Silent
        </SecondaryButton>
        <SecondaryButton hotkey="3" title="Own title">
          Titled
        </SecondaryButton>
      </>,
    );
    expect(
      screen.getByRole('button', { name: 'Custom' }).getAttribute('title'),
    ).toBe('Press 1 to approve');
    const silent = screen.getByRole('button', { name: 'Silent' });
    expect(silent.hasAttribute('title')).toBe(false);
    expect(silent.getAttribute('data-hotkey')).toBe('2');
    expect(
      screen.getByRole('button', { name: 'Titled' }).getAttribute('title'),
    ).toBe('Own title');
  });

  it('adds nothing without a hotkey', () => {
    render(<SecondaryButton>Plain</SecondaryButton>);
    const button = screen.getByRole('button', { name: 'Plain' });
    for (const attr of ['data-hotkey', 'aria-keyshortcuts', 'title'])
      expect(button.hasAttribute(attr), attr).toBe(false);
  });
});

describe('asChild with a hotkey', () => {
  function link(hotkey: string | undefined): React.ReactNode {
    return (
      <SecondaryButton asChild hotkey={hotkey}>
        <a href="/somewhere">
          <span data-testid="label">Open</span>
        </a>
      </SecondaryButton>
    );
  }

  it('puts the hotkey on the child element and keeps the label', () => {
    const { rerender } = render(link(undefined));
    const anchor = screen.getByRole('link');
    const label = screen.getByTestId('label');
    expect(anchor.getAttribute('href')).toBe('/somewhere');
    expect(anchor.getAttribute('data-slot')).toBe('button');

    rerender(link('3'));
    expect(screen.getByRole('link')).toBe(anchor);
    expect(anchor.getAttribute('data-hotkey')).toBe('3');
    expect(anchor.getAttribute('aria-keyshortcuts')).toBe('3');
    expect(anchor.getAttribute('title')).toBe('Press 3 for keyboard shortcut');
    expect(screen.getByTestId('label')).toBe(label);

    rerender(link(undefined));
    expect(anchor.hasAttribute('data-hotkey')).toBe(false);
    expect(screen.getByTestId('label')).toBe(label);
  });
});
