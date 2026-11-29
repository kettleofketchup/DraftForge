// @vitest-environment jsdom
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ScrollArea } from '~/components/ui/scroll-area';

describe('ScrollArea padding', () => {
  it('pads the scrolled content, not the root', () => {
    const { container } = render(
      <ScrollArea
        className="-mx-6 min-h-0 flex-1 px-6 sm:pr-4 pointer-events-auto"
        viewportProps={{ className: 'pb-2' }}
      >
        <button type="button">flush</button>
      </ScrollArea>,
    );
    const root = container.querySelector('[data-slot="scroll-area"]');
    const viewport = container.querySelector(
      '[data-slot="scroll-area-viewport"]',
    );
    expect(root).toHaveClass(
      '-mx-6',
      'min-h-0',
      'flex-1',
      'pointer-events-auto',
    );
    expect(root).not.toHaveClass('px-6', 'sm:pr-4');
    expect(viewport).toHaveClass('px-6', 'sm:pr-4', 'pb-2');
  });
});
