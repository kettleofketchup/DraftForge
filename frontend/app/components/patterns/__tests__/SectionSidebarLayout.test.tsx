// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import * as React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import {
  useSectionSidebarLayout,
  type SectionSidebarLayoutOptions,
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

function LayoutHarness<V extends string>(
  props: Omit<SectionSidebarLayoutOptions<V>, 'open' | 'testIdPrefix'>,
) {
  const { frame, panels } = useSectionSidebarLayout<V>({
    open: true,
    testIdPrefix: 'fixture',
    ...props,
  });
  return <div role="dialog">{frame(<div>{panels}</div>)}</div>;
}

function renderLayout<V extends string>(
  props: Omit<SectionSidebarLayoutOptions<V>, 'open' | 'testIdPrefix'>,
) {
  return render(
    <TooltipProvider>
      <LayoutHarness<V> {...props} />
    </TooltipProvider>,
  );
}

function selectTab(value: string) {
  const tab = screen.getByTestId(`fixture-tab-${value}`);
  fireEvent.mouseDown(tab, { button: 0 });
  fireEvent.click(tab);
}

let mobile = false;
const mediaListeners = new Set<() => void>();

function setMobile(next: boolean) {
  act(() => {
    mobile = next;
    for (const notify of mediaListeners) notify();
  });
}

function StatefulField() {
  const [text, setText] = React.useState('');
  return (
    <input
      aria-label="Stateful field"
      data-testid="stateful-field"
      value={text}
      onChange={(e) => setText(e.target.value)}
    />
  );
}

describe('useSectionSidebarLayout', () => {
  const originalMatchMedia = window.matchMedia;
  beforeEach(() => {
    mobile = false;
    mediaListeners.clear();
    window.matchMedia = ((query: string) => ({
      get matches() {
        return mobile;
      },
      media: query,
      onchange: null,
      addEventListener: (_: string, notify: () => void) =>
        mediaListeners.add(notify),
      removeEventListener: (_: string, notify: () => void) =>
        mediaListeners.delete(notify),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })) as unknown as typeof window.matchMedia;
  });
  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    vi.unstubAllGlobals();
  });

  it('searchless layout registers no search shortcuts', () => {
    const observed: Node[] = [];
    const RealObserver = globalThis.MutationObserver;
    vi.stubGlobal(
      'MutationObserver',
      class extends RealObserver {
        observe(target: Node, options?: MutationObserverInit) {
          observed.push(target);
          super.observe(target, options);
        }
      },
    );
    renderLayout<Value>({
      sections,
      searchable: false,
      navLabel: 'Connection sections',
      sidebarWidth: '18rem',
    });

    expect(screen.queryByTestId('fixture-search')).toBeNull();
    expect(screen.queryByRole('searchbox')).toBeNull();

    const tab = screen.getByTestId('fixture-tab-general');
    expect(fireEvent.keyDown(tab, { key: '/' })).toBe(true);
    expect(fireEvent.keyDown(tab, { key: 'k', ctrlKey: true })).toBe(true);
    expect(fireEvent.keyDown(tab, { key: 'k', metaKey: true })).toBe(true);
    expect(
      observed.some(
        (n) => n instanceof Element && n.closest('[data-section]') === n,
      ),
    ).toBe(false);

    expect(
      screen.getByRole('tablist', { name: 'Connection sections' }),
    ).toBeTruthy();
    const width = screen
      .getByTestId('fixture-sidebar')
      .closest<HTMLElement>('[style]');
    expect(width?.style.getPropertyValue('--sidebar-width')).toBe('18rem');
  });

  it('leaves the active trigger as the only desktop navigation focus stop', () => {
    renderLayout<Value>({ sections, searchable: false });
    expect(screen.getByRole('tablist').tabIndex).toBe(-1);
    expect(screen.getByTestId('fixture-tab-general').tabIndex).toBe(0);
    expect(screen.getByTestId('fixture-tab-details').tabIndex).toBe(-1);
  });

  it('opens phone sections from a drawer named by navLabel', () => {
    mobile = true;
    renderLayout<Value>({
      sections,
      searchable: false,
      navLabel: 'Connection sections',
    });
    const toggle = screen.getByTestId('fixture-nav-toggle');
    expect(toggle.getAttribute('aria-label')).toBe(
      'Connection sections, showing General',
    );
    expect(screen.queryByRole('tablist')).toBeNull();
    expect(screen.getByRole('tabpanel', { name: 'General' })).toBeTruthy();

    fireEvent.click(toggle);
    const list = screen.getByRole('tablist', { name: 'Connection sections' });
    expect(list.tabIndex).toBe(-1);
    expect(screen.getByTestId('fixture-tab-general').tabIndex).toBe(0);
    expect(screen.getByTestId('fixture-tab-details').tabIndex).toBe(-1);
    expect(screen.queryByRole('searchbox')).toBeNull();

    selectTab('details');
    expect(screen.queryByRole('tablist')).toBeNull();
    expect(
      screen.getByTestId('fixture-nav-toggle').getAttribute('aria-label'),
    ).toBe('Connection sections, showing Details');
    expect(screen.getByRole('tabpanel', { name: 'Details' })).toBeTruthy();
  });

  it('uses navLabel for ungrouped sections and keeps search by default', () => {
    renderLayout<Value>({
      sections: sections.map(({ group: _group, ...s }) => s),
      navLabel: 'Connection sections',
    });
    expect(screen.getByTestId('fixture-search')).toBeTruthy();
    expect(
      screen.getByRole('group', { name: 'Connection sections' }),
    ).toBeTruthy();
    const width = screen
      .getByTestId('fixture-sidebar')
      .closest<HTMLElement>('[style]');
    expect(width?.style.getPropertyValue('--sidebar-width')).toBe('15rem');
  });

  it('mount policies preserve existing lazy defaults', () => {
    type P = 'start' | 'active' | 'visited' | 'always' | 'lazy' | 'eager';
    const policySections: SettingsSection<P>[] = [
      { value: 'start', label: 'Start', content: <p>start body</p> },
      {
        value: 'active',
        label: 'Active',
        mountPolicy: 'active',
        content: <p>active body</p>,
      },
      {
        value: 'visited',
        label: 'Visited',
        mountPolicy: 'visited',
        content: <p>visited body</p>,
      },
      {
        value: 'always',
        label: 'Always',
        mountPolicy: 'always',
        lazy: true,
        content: <p>always body</p>,
      },
      { value: 'lazy', label: 'Lazy', lazy: true, content: <p>lazy body</p> },
      { value: 'eager', label: 'Eager', content: <p>eager body</p> },
    ];
    renderLayout<P>({ sections: policySections, searchable: false });

    expect(screen.queryByText('active body')).toBeNull();
    expect(screen.queryByText('visited body')).toBeNull();
    expect(screen.queryByText('lazy body')).toBeNull();
    expect(screen.getByText('always body')).toBeTruthy();
    expect(screen.getByText('eager body')).toBeTruthy();

    selectTab('active');
    expect(screen.getByText('active body')).toBeTruthy();
    selectTab('visited');
    expect(screen.queryByText('active body')).toBeNull();
    expect(screen.getByText('visited body')).toBeTruthy();
    selectTab('lazy');
    expect(screen.getByText('visited body')).toBeTruthy();
    expect(screen.getByText('lazy body')).toBeTruthy();
    selectTab('start');
    expect(screen.getByText('visited body')).toBeTruthy();
    expect(screen.getByText('lazy body')).toBeTruthy();
    expect(screen.queryByText('active body')).toBeNull();
  });

  it('controlled missing section falls back to first', () => {
    const onValueChange = vi.fn();
    renderLayout<Value>({
      sections,
      value: 'missing',
      onValueChange,
      searchable: false,
    });

    expect(
      screen.getByTestId('fixture-tab-general').getAttribute('data-state'),
    ).toBe('active');
    expect(screen.getByText('General content')).toBeTruthy();
    expect(onValueChange).not.toHaveBeenCalled();

    selectTab('details');
    expect(onValueChange).toHaveBeenCalledTimes(1);
    expect(onValueChange).toHaveBeenCalledWith('details');
  });

  it('breakpoint swap retains panel state', () => {
    renderLayout<Value>({
      sections: [{ ...sections[0], content: <StatefulField /> }, sections[1]],
      searchable: false,
    });
    const field = screen.getByTestId('stateful-field') as HTMLInputElement;
    fireEvent.change(field, { target: { value: 'kept' } });

    setMobile(true);
    expect(screen.queryByTestId('fixture-sidebar')).toBeNull();
    expect(screen.getByTestId('stateful-field')).toBe(field);
    expect(field.value).toBe('kept');

    setMobile(false);
    expect(screen.getByTestId('fixture-sidebar')).toBeTruthy();
    expect(screen.getByTestId('stateful-field')).toBe(field);
    expect(field.value).toBe('kept');
  });

  it.each([
    ['on', 'On'],
    ['off', 'Off'],
    ['locked', 'Locked'],
    ['warning', 'No key'],
    ['error', 'Failed'],
  ] as const)(
    'renders semantic status and accessible label in both navigations (%s)',
    (tone, label) => {
      renderLayout<Value>({
        sections: [{ ...sections[0], status: { tone, label } }, sections[1]],
      });
      const desktop = screen.getByTestId('fixture-tab-general-status');
      expect(desktop.getAttribute('data-status')).toBe(tone);
      expect(desktop.querySelector('[data-status-dot]')).toBeNull();
      expect(desktop.textContent).toContain(label);
      expect(screen.getByTestId('fixture-tab-general').contains(desktop)).toBe(
        true,
      );
      expect(screen.queryByTestId('fixture-tab-details-status')).toBeNull();

      setMobile(true);
      expect(screen.queryByTestId('fixture-tab-general-status')).toBeNull();
      fireEvent.click(screen.getByTestId('fixture-nav-toggle'));
      const drawer = screen.getByTestId('fixture-tab-general-status');
      expect(drawer.getAttribute('data-status')).toBe(tone);
      expect(drawer.textContent).toContain(label);
    },
  );

  it('validation keeps the sidebar status label with one error indicator', () => {
    renderLayout<Value>({
      sections: [
        { ...sections[0], status: { tone: 'on', label: 'On' }, invalid: true },
        sections[1],
      ],
    });
    const tab = screen.getByTestId('fixture-tab-general');
    expect(tab.textContent).toContain('On');
    expect(tab.querySelectorAll('[aria-label="Has errors"]')).toHaveLength(1);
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
