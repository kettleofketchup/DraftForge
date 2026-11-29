// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Button } from '~/components/ui/button';
import {
  ConfirmButton,
  EditButton,
  NavButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { TooltipProvider } from '~/components/ui/tooltip';

function classesOf(name: string): string[] {
  return screen.getByRole('button', { name }).className.split(/\s+/);
}

describe('Button interaction classes', () => {
  it('grows the surface, never the box, on hover', () => {
    render(
      <TooltipProvider>
        <Button>Plain</Button>
        <PrimaryButton>Primary</PrimaryButton>
        <SecondaryButton>Secondary</SecondaryButton>
        <ConfirmButton>Confirm</ConfirmButton>
        <EditButton>Edit</EditButton>
        <NavButton>Nav</NavButton>
      </TooltipProvider>,
    );
    for (const name of [
      'Plain',
      'Primary',
      'Secondary',
      'Confirm',
      'Edit',
      'Nav',
    ]) {
      const classes = classesOf(name);
      expect(
        classes.filter((c) => /(^|:)hover:scale-/.test(c)),
        name,
      ).toEqual([]);
      expect(classes, name).toContain('active:scale-[0.95]');
      expect(classes, name).toContain('btn-surface');
      expect(classes, name).toContain('isolate');
    }
  });

  it('lets a caller position override relative without losing the surface', () => {
    render(<Button className="fixed bottom-4 right-4">Fab</Button>);
    const classes = classesOf('Fab');
    expect(classes).toContain('fixed');
    expect(classes).not.toContain('relative');
    expect(classes).toContain('btn-surface');
  });

  it('lets a caller className override the press scale and transition', () => {
    render(
      <Button className="active:scale-100 transition-colors duration-500">
        Override
      </Button>,
    );
    const classes = classesOf('Override');
    expect(classes).toContain('active:scale-100');
    expect(classes).not.toContain('active:scale-[0.95]');
    expect(classes).toContain('transition-colors');
    expect(classes).not.toContain('transition-all');
    expect(classes).toContain('duration-500');
  });
});
