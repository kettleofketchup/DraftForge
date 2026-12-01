// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import {
  useSectionSidebarLayout,
  type SettingsSection,
} from '../SectionSidebarLayout';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= vi.fn();

type Value = 'general' | 'details';

const sections: SettingsSection<Value>[] = [
  {
    value: 'general',
    label: 'General',
    group: 'Connection',
    content: <p>General content</p>,
  },
  {
    value: 'details',
    label: 'Details',
    group: 'Connection',
    content: <p>Details content</p>,
  },
];

function Harness({ onValueChange }: { onValueChange: (v: Value) => void }) {
  const { frame, panels } = useSectionSidebarLayout<Value>({
    open: true,
    sections,
    testIdPrefix: 'fixture',
    onValueChange,
  });
  return <div role="dialog">{frame(<div>{panels}</div>)}</div>;
}

describe('useSectionSidebarLayout', () => {
  const originalMatchMedia = window.matchMedia;
  beforeEach(() => {
    window.matchMedia = ((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })) as unknown as typeof window.matchMedia;
  });
  afterEach(() => {
    window.matchMedia = originalMatchMedia;
  });

  it('renders a controlled section with existing group and test-id contracts', () => {
    const onValueChange = vi.fn();
    render(
      <TooltipProvider>
        <Harness onValueChange={onValueChange} />
      </TooltipProvider>,
    );

    expect(screen.getByTestId('fixture-sidebar')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Connection' })).toBeTruthy();
    expect(screen.getByText('General content')).toBeTruthy();

    const details = screen.getByTestId('fixture-tab-details');
    fireEvent.mouseDown(details, { button: 0 });
    fireEvent.click(details);

    expect(onValueChange).toHaveBeenCalledWith('details');
    expect(details.getAttribute('data-state')).toBe('active');
    expect(screen.getByText('Details content')).toBeTruthy();
    expect(
      screen.getByText('General content').closest('[data-section]'),
    ).toHaveProperty('hidden', true);
  });
});
