// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { CancelButton } from '../CancelButton';
import { ConfirmButton } from '../ConfirmButton';
import { DestructiveButton } from '../DestructiveButton';
import { EditButton } from '../EditButton';
import { RemoveIconButton } from '../icons/RemoveIconButton';
import { TrashIconButton } from '../icons/TrashIconButton';
import { PrimaryButton } from '../PrimaryButton';
import { SecondaryButton } from '../SecondaryButton';
import { SubmitButton } from '../SubmitButton';
import { WarningButton } from '../WarningButton';

type Size = 'xs' | 'sm' | 'default' | 'lg' | 'content' | 'content-sm';

const WRAPPERS = {
  Primary: PrimaryButton,
  Secondary: SecondaryButton,
  SecondaryRed: (p: React.ComponentProps<typeof SecondaryButton>) => (
    <SecondaryButton color="red" {...p} />
  ),
  Cancel: CancelButton,
  Confirm: ConfirmButton,
  ConfirmDestructive: (p: React.ComponentProps<typeof ConfirmButton>) => (
    <ConfirmButton variant="destructive" {...p} />
  ),
  Submit: SubmitButton,
  Destructive: DestructiveButton,
  Warning: WarningButton,
  Edit: EditButton,
} as const;

const SIZING =
  /^(?:[a-z-]+:)*!?(?:min-|max-)?(?:h|size)-|^(?:[a-z-]+:)*!?p[ytb]?-/;

function sizingClasses(name: string): string[] {
  return screen
    .getByRole('button', { name })
    .className.split(/\s+/)
    .filter((c) => SIZING.test(c))
    .sort();
}

function renderAll(size: Size | undefined) {
  render(
    <TooltipProvider>
      {Object.entries(WRAPPERS).map(([name, C]) => (
        <C key={name} size={size}>
          {name}
        </C>
      ))}
    </TooltipProvider>,
  );
}

describe('brand button size contract', () => {
  it.each([undefined, 'xs', 'sm', 'lg', 'content', 'content-sm'] as const)(
    'every wrapper renders the same height classes at size=%s',
    (size) => {
      renderAll(size);
      const expected = sizingClasses('Primary');
      for (const name of Object.keys(WRAPPERS)) {
        expect(sizingClasses(name), name).toEqual(expected);
      }
    },
  );

  it('gives every wrapper a 44px touch target below sm only', () => {
    renderAll(undefined);
    for (const name of Object.keys(WRAPPERS)) {
      const classes = sizingClasses(name);
      expect(classes, name).toContain('min-h-11');
      expect(classes, name).toContain('sm:min-h-0');
    }
  });

  it('sizes icon wrappers through Button sizes, not class overrides', () => {
    render(
      <TooltipProvider>
        <TrashIconButton tooltip="Trash default" />
        <TrashIconButton tooltip="Trash small" size="sm" />
        <RemoveIconButton label="Remove" />
      </TooltipProvider>,
    );
    expect(sizingClasses('Trash default')).toEqual(['size-9']);
    expect(sizingClasses('Trash small')).toEqual(['size-8']);
    expect(sizingClasses('Remove')).toEqual(['size-5']);
  });

  it('keeps brand icon buttons square at the touch target', () => {
    render(
      <TooltipProvider>
        <SecondaryButton size="icon-sm" aria-label="Small icon" />
        <SecondaryButton size="icon" aria-label="Icon" />
      </TooltipProvider>,
    );
    expect(sizingClasses('Small icon')).toEqual(['size-11', 'sm:size-8']);
    expect(sizingClasses('Icon')).toEqual(['size-11', 'sm:size-9']);
  });

  it('collapses icon-mobile to a square touch target below sm only', () => {
    render(
      <TooltipProvider>
        <WarningButton size="icon-mobile" aria-label="Collapsing">
          <svg />
          <span className="hidden sm:inline">Label</span>
        </WarningButton>
      </TooltipProvider>,
    );
    const button = screen.getByRole('button', { name: 'Collapsing' });
    expect(sizingClasses('Collapsing')).toEqual(['size-11', 'sm:h-9']);
    const classes = button.className.split(/\s+/);
    expect(classes).toEqual(
      expect.arrayContaining(['px-0', 'sm:px-3', 'sm:w-auto']),
    );
  });

  it('collapses icon-mobile-sm to the touch square, small text size from sm', () => {
    render(
      <TooltipProvider>
        <SecondaryButton size="icon-mobile-sm" aria-label="Small collapsing">
          <svg />
          <span className="hidden sm:inline">Label</span>
        </SecondaryButton>
      </TooltipProvider>,
    );
    expect(sizingClasses('Small collapsing')).toEqual(['size-11', 'sm:h-8']);
    const classes = screen
      .getByRole('button', { name: 'Small collapsing' })
      .className.split(/\s+/);
    expect(classes).toEqual(
      expect.arrayContaining(['px-0', 'sm:px-2.5', 'sm:w-auto']),
    );
  });

  it('grows content sizes with wrapped labels above the touch floor', () => {
    render(
      <TooltipProvider>
        <SecondaryButton size="content">Content</SecondaryButton>
        <SecondaryButton size="content-sm">Compact content</SecondaryButton>
      </TooltipProvider>,
    );
    expect(sizingClasses('Content')).toEqual([
      'h-auto',
      'min-h-11',
      'py-2',
      'sm:min-h-9',
    ]);
    expect(sizingClasses('Compact content')).toEqual([
      'h-auto',
      'min-h-11',
      'py-1',
      'sm:min-h-8',
    ]);
  });

  it('lets a caller opt out of the touch target', () => {
    render(
      <TooltipProvider>
        <PrimaryButton touch={false}>Dense</PrimaryButton>
      </TooltipProvider>,
    );
    expect(sizingClasses('Dense')).not.toContain('min-h-11');
  });
});
