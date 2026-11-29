// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { FormDialog, type FormDialogSize } from '../FormDialog';

// Radix ScrollArea needs ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function renderDialog(size: FormDialogSize) {
  render(
    <TooltipProvider>
      <FormDialog
        open
        onOpenChange={() => {}}
        title="Sized"
        onSubmit={() => {}}
        size={size}
        data-testid="sized-dialog"
      >
        <div>body</div>
      </FormDialog>
    </TooltipProvider>,
  );
  const content = screen.getByTestId('sized-dialog');
  const scrollArea = content.querySelector('[data-slot="scroll-area"]');
  const viewport = content.querySelector('[data-slot="scroll-area-viewport"]');
  if (!scrollArea || !viewport) throw new Error('scroll area missing');
  return { content, scrollArea, viewport };
}

describe('FormDialog size', () => {
  it("'screen' fills the height and lets the ScrollArea flex", () => {
    const { content, scrollArea, viewport } = renderDialog('screen');
    expect(content).toHaveClass(
      'flex',
      'flex-col',
      'overflow-hidden',
      'min-w-full',
      'sm:h-[95vh]',
    );
    expect(content).not.toHaveClass('sm:h-auto');
    expect(scrollArea).toHaveClass('flex-1', 'min-h-0', '-mx-6');
    expect(scrollArea).not.toHaveClass('px-6', 'sm:max-h-[60vh]');
    expect(viewport).toHaveClass('px-7', 'py-1');
  });

  it("'lg' keeps the capped ScrollArea", () => {
    const { content, scrollArea, viewport } = renderDialog('lg');
    expect(content).toHaveClass('sm:h-auto', 'sm:max-w-lg', 'md:max-w-2xl');
    expect(content).not.toHaveClass('overflow-hidden', 'min-w-full');
    expect(scrollArea).toHaveClass(
      'max-h-[calc(100svh-10rem)]',
      'sm:max-h-[60vh]',
    );
    expect(scrollArea).not.toHaveClass('flex-1', 'pr-4');
    expect(viewport).toHaveClass('p-1', 'pr-5');
  });

  it('scrollViewportClassName replaces the viewport padding', () => {
    render(
      <TooltipProvider>
        <FormDialog
          open
          onOpenChange={() => {}}
          title="Custom"
          onSubmit={() => {}}
          scrollViewportClassName="pl-1 pr-7"
          data-testid="custom-dialog"
        >
          <div>body</div>
        </FormDialog>
      </TooltipProvider>,
    );
    const viewport = screen
      .getByTestId('custom-dialog')
      .querySelector('[data-slot="scroll-area-viewport"]');
    expect(viewport).toHaveClass('pl-1', 'pr-7');
    expect(viewport).not.toHaveClass('p-1', 'pr-5');
  });
});
