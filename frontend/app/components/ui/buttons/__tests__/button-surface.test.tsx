// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '~/components/ui/alert-dialog';
import { BrandDropdownMenu } from '~/components/ui/brand-dropdown-menu';
import { MobileNavDropdown } from '~/components/ui/mobile-nav-dropdown';
import { cn } from '~/lib/utils';
import {
  CancelButton,
  ChevronNavButton,
  ConfirmButton,
  DestructiveButton,
  DotabuffButton,
  DotabuffIconButton,
  EditButton,
  EditIconButton,
  HighlightButton,
  NavButton,
  PlusIconButton,
  PrimaryButton,
  SecondaryButton,
  SubmitButton,
  TrashIconButton,
  ViewIconButton,
  WarningButton,
  brandGlowLift,
  brandGradient,
  buttonDisabled,
  buttonLift,
} from '../index';

const GRADIENT = '[background-image:var(--brand-gradient)]';
const ANNOUNCED = '[--control-image:var(--brand-gradient)]';

const dropdown = (variant: 'primary' | 'secondary' | 'admin') => (
  <BrandDropdownMenu
    label="Menu"
    variant={variant}
    actions={[{ key: 'a', icon: null, label: 'A', onClick: () => undefined }]}
  />
);

const inDialog = (button: ReactElement) => (
  <AlertDialog open>
    <AlertDialogContent>
      <AlertDialogTitle>Title</AlertDialogTitle>
      <AlertDialogDescription>Text</AlertDialogDescription>
      {button}
    </AlertDialogContent>
  </AlertDialog>
);

/** The buttons drawn with the opaque main gradient, over bg-primary. */
const MAIN: [string, ReactElement][] = [
  ['PrimaryButton', <PrimaryButton key="b">x</PrimaryButton>],
  ['PrimaryButton flat', <PrimaryButton key="b" depth={false} />],
  ['NavButton', <NavButton key="b" direction="next" />],
  ['NavButton flat', <NavButton key="b" direction="next" depth={false} />],
  ['ChevronNavButton', <ChevronNavButton key="b" direction="left" />],
  ['PlusIconButton', <PlusIconButton key="b" />],
  ['ViewIconButton', <ViewIconButton key="b" />],
  ['SubmitButton', <SubmitButton key="b">x</SubmitButton>],
  ['ConfirmButton', <ConfirmButton key="b">x</ConfirmButton>],
  ['ConfirmButton flat', <ConfirmButton key="b" depth={false} />],
  ['ConfirmButton success', <ConfirmButton key="b" variant="success" />],
  [
    'ConfirmButton success flat',
    <ConfirmButton key="b" variant="success" depth={false} />,
  ],
  ['CancelButton success', <CancelButton key="b" variant="success" />],
  ['AlertDialogAction', inDialog(<AlertDialogAction>x</AlertDialogAction>)],
  ['primary dropdown', dropdown('primary')],
];

const OTHER: [string, ReactElement][] = [
  ...(['green', 'blue', 'yellow'] as const).map(
    (color): [string, ReactElement] => [
      `PrimaryButton ${color}`,
      <PrimaryButton key="b" color={color} />,
    ],
  ),
  ['SecondaryButton', <SecondaryButton key="b" />],
  ['SecondaryButton depth', <SecondaryButton key="b" depth />],
  ...(
    [
      'green',
      'blue',
      'purple',
      'orange',
      'red',
      'sky',
      'cyan',
      'emerald',
    ] as const
  ).map((color): [string, ReactElement] => [
    `SecondaryButton ${color}`,
    <SecondaryButton key="b" color={color} />,
  ]),
  ['SubmitButton flat', <SubmitButton key="b" depth={false} />],
  ...(['destructive', 'warning'] as const).flatMap(
    (variant): [string, ReactElement][] => [
      [`ConfirmButton ${variant}`, <ConfirmButton key="b" variant={variant} />],
      [
        `ConfirmButton ${variant} flat`,
        <ConfirmButton key="b" variant={variant} depth={false} />,
      ],
    ],
  ),
  ['CancelButton', <CancelButton key="b" />],
  ['CancelButton flat', <CancelButton key="b" depth={false} />],
  [
    'CancelButton success flat',
    <CancelButton key="b" variant="success" depth={false} />,
  ],
  ['CancelButton destructive', <CancelButton key="b" variant="destructive" />],
  [
    'CancelButton destructive flat',
    <CancelButton key="b" variant="destructive" depth={false} />,
  ],
  ['EditButton', <EditButton key="b">x</EditButton>],
  ['EditButton flat', <EditButton key="b" depth={false} />],
  ['EditIconButton', <EditIconButton key="b" />],
  ['DestructiveButton', <DestructiveButton key="b" />],
  ['DestructiveButton flat', <DestructiveButton key="b" depth={false} />],
  ['WarningButton', <WarningButton key="b" />],
  ['WarningButton flat', <WarningButton key="b" depth={false} />],
  ['HighlightButton', <HighlightButton key="b">x</HighlightButton>],
  ['TrashIconButton', <TrashIconButton key="b" />],
  [
    'DotabuffButton',
    <DotabuffButton key="b" steamAccountId={1} responsive={false} />,
  ],
  ['DotabuffIconButton', <DotabuffIconButton key="b" steamAccountId={1} />],
  ['AlertDialogCancel', inDialog(<AlertDialogCancel>x</AlertDialogCancel>)],
  ['secondary dropdown', dropdown('secondary')],
  ['admin dropdown', dropdown('admin')],
];

function control(element: ReactElement): HTMLElement {
  render(element);
  const scope = screen.queryByRole('alertdialog');
  return (
    (scope ? within(scope) : screen).queryByRole('button') ??
    screen.getByRole('link')
  );
}

const FIXED = /text-white|text-black|rgba\(/;

describe('main action buttons', () => {
  it.each(MAIN)('%s keeps bg-primary under the gradient', (_name, element) => {
    const classes = control(element).className;
    expect(classes).toContain(GRADIENT);
    expect(classes).toContain(ANNOUNCED);
    expect(classes).toMatch(/(^|\s)bg-primary(\s|$)/);
    expect(classes).not.toMatch(FIXED);
  });
});

// A border colour alone paints nothing: no button that uses the recipe has a
// border width.
it.each(MAIN)('%s can draw the main fill outline', (_name, element) => {
  const { classList } = control(element);
  expect(classList).toContain('inset-ring');
  expect(classList).toContain('inset-ring-primary-fill-border');
});

describe('every other button', () => {
  it.each(OTHER)('%s has no bg-primary underneath', (_name, element) => {
    const classes = control(element).className;
    expect(classes).not.toContain(GRADIENT);
    expect(classes).not.toMatch(/(^|\s)(hover:)?bg-primary(\/90)?(\s|$)/);
    expect(classes).not.toMatch(FIXED);
  });
});

it('a caller replaces the shape and the surface', () => {
  const { classList } = control(
    <SecondaryButton className="rounded-full bg-card" />,
  );
  expect([...classList]).toEqual(
    expect.arrayContaining(['rounded-full', 'bg-card']),
  );
  expect(classList).not.toContain('rounded-button');
  expect(classList).not.toContain('bg-brand-secondary');
});

it('a caller replaces the button weight', () => {
  const { classList } = control(<SecondaryButton className="font-bold" />);
  expect(classList).toContain('font-bold');
  expect(classList).not.toContain('font-(--button-weight)');
});

it('the admin dropdown follows the theme on hover', () => {
  const { classList } = control(dropdown('admin'));
  expect(classList).toContain('hover:bg-brand-error-hover');
  expect(classList).toContain(
    'hover:[filter:var(--primary-fill-hover-filter)]',
  );
});

it.each([
  ['NavButton', <NavButton key="b" direction="next" disabled />],
  ['primary dropdown', dropdown('primary')],
])('a disabled %s takes its icon colour from the theme', (_name, element) => {
  expect(control(element).classList).toContain(
    'disabled:[&_svg]:text-disabled-icon',
  );
});

it('the page menu shows the main fill, not a field, under its label', () => {
  render(
    <MobileNavDropdown
      options={[{ value: 'a', label: 'A' }]}
      value="a"
      onValueChange={() => {}}
    />,
  );
  const { classList } = screen.getByRole('combobox');
  expect(classList).toContain('dark:bg-primary-fill-inset');
  expect([...classList].filter((c) => c.includes('bg-input'))).toEqual([]);
});

it('a disabled NavButton names the gradient it keeps', () => {
  const { classList } = control(<NavButton direction="next" disabled />);
  expect(classList).toContain(ANNOUNCED);
  expect(classList).toContain('disabled:bg-disabled');
});

it('the lift replaces a stock shadow and keeps its tint', () => {
  expect(cn(buttonLift, brandGradient, brandGlowLift).split(' ')).toEqual(
    expect.arrayContaining([
      'shadow-brand-lift',
      'shadow-black/30',
      '[--button-highlight:var(--button-highlight-tint)]',
    ]),
  );
  expect(cn(buttonLift, brandGlowLift).split(' ')).not.toContain('shadow-lg');
});

it('the disabled opacity replaces the one of Button', () => {
  expect(cn('disabled:opacity-50', buttonDisabled)).not.toContain('opacity-50');
});
