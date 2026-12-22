// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useEffect, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Tabs, TabsContent } from '~/components/ui/tabs';
import {
  OrgSectionNavigation,
  type OrgSettingsNavigation,
} from '../OrgSectionNavigation';
import type { OrgSectionDescriptor } from '../orgNavigation';

const sections: OrgSectionDescriptor[] = [
  { value: 'leagues', label: 'Leagues', count: 2, keywords: ['competition'] },
  { value: 'events', label: 'Events', count: 3, keywords: ['schedule'] },
  { value: 'users', label: 'Users', count: 8, keywords: ['members', 'roster'] },
  { value: 'claims', label: 'Claims', pendingCount: 4, keywords: ['review'] },
];
let mobile = false;
let listeners: Set<() => void>;
function resize(value: boolean) {
  act(() => {
    mobile = value;
    listeners.forEach((fn) => fn());
  });
}
beforeEach(() => {
  mobile = false;
  listeners = new Set();
  vi.stubGlobal('matchMedia', () => ({
    matches: mobile,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
function Harness({
  active = 'events',
  id = 1,
  items = sections,
  onChange = vi.fn(),
  onMount = vi.fn(),
  settings,
}: {
  active?: string;
  id?: number;
  items?: OrgSectionDescriptor[];
  onChange?: (value: string) => void;
  onMount?: () => void;
  settings?: OrgSettingsNavigation;
}) {
  const [value, setValue] = useState(active);
  return (
    <Tabs value={value} onValueChange={setValue} orientation="vertical">
      <OrgSectionNavigation
        organizationId={id}
        organizationName="Navigation Test Org"
        sections={items}
        activeValue={value}
        onValueChange={(next) => {
          onChange(next);
          setValue(next);
        }}
        settings={settings}
      />
      <TabsContent
        value="events"
        aria-label="Events"
        aria-labelledby={undefined}
      >
        <Panel onMount={onMount} />
      </TabsContent>
      <TabsContent value="users" aria-label="Users" aria-labelledby={undefined}>
        Member content
      </TabsContent>
    </Tabs>
  );
}
function Panel({ onMount }: { onMount: () => void }) {
  useEffect(onMount, [onMount]);
  return <input aria-label="Local edit" defaultValue="unchanged" />;
}
const search = () =>
  screen.getByTestId(`org-section-search-${mobile ? 'mobile' : 'desktop'}`);

it('leaves a scroll gutter for the drawer menu focus rings', async () => {
  mobile = true;
  render(<Harness />);
  await userEvent.click(screen.getByTestId('org-section-launcher'));
  expect(
    screen.getByRole('navigation', { name: 'Organization sections' }),
  ).toHaveClass('scroll-gutter');
});

describe('desktop section navigation', () => {
  it.each([{ isComposing: true }, { keyCode: 229 }])(
    'does not navigate while committing IME input %j',
    (composition) => {
      const change = vi.fn();
      render(<Harness onChange={change} />);
      fireEvent.change(search(), { target: { value: 'members' } });
      fireEvent.keyDown(search(), { key: 'Enter', ...composition });
      expect(change).not.toHaveBeenCalled();
      expect(screen.getByLabelText('Local edit')).toBeTruthy();
    },
  );
  it('neutralizes list-item wrappers inside the tablist', () => {
    render(<Harness />);
    const wrappers = screen.getByRole('tablist').querySelectorAll('li');
    expect(wrappers.length).toBe(4);
    wrappers.forEach((item) => expect(item.getAttribute('role')).toBe('none'));
  });
  it('retains active content without selecting and counts only genuine matches', () => {
    const change = vi.fn();
    render(<Harness onChange={change} />);
    fireEvent.change(search(), { target: { value: 'members' } });
    expect(
      screen.getAllByRole('tab').map((el) => el.getAttribute('data-testid')),
    ).toEqual(['org-tab-events', 'org-tab-users']);
    expect(
      screen.getByTestId('org-tab-events').getAttribute('data-retained'),
    ).toBe('true');
    expect(screen.getByRole('status').textContent).toBe('1 matching section');
    expect(screen.getByRole('tabpanel').getAttribute('aria-label')).toBe(
      'Events',
    );
    expect(change).not.toHaveBeenCalled();
    fireEvent.change(search(), { target: { value: 'missing' } });
    expect(screen.getByRole('status').textContent).toContain(
      'No sections match',
    );
    fireEvent.keyDown(search(), { key: 'Enter' });
    expect(change).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Local edit')).toBeTruthy();
  });
  it('Enter prevents submission and selects first real match; Escape clears', () => {
    const change = vi.fn();
    render(<Harness onChange={change} />);
    fireEvent.change(search(), { target: { value: 'members' } });
    expect(fireEvent.keyDown(search(), { key: 'Enter' })).toBe(false);
    expect(change).toHaveBeenCalledWith('users');
    fireEvent.keyDown(search(), { key: 'Escape' });
    expect((search() as HTMLInputElement).value).toBe('');
    expect(screen.getByRole('tablist').getAttribute('aria-orientation')).toBe(
      'vertical',
    );
  });
  it('supports vertical tab keyboard navigation and panel associations', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByTestId('org-tab-events').focus();
    await user.keyboard('{ArrowDown}');
    const tab = screen.getByTestId('org-tab-users');
    expect(document.activeElement).toBe(tab);
    expect(tab.getAttribute('aria-selected')).toBe('true');
    expect(tab.getAttribute('aria-controls')).toBe(
      screen.getByRole('tabpanel').id,
    );
  });
  it('removes revoked results and retention while query remains', () => {
    const { rerender } = render(<Harness active="claims" />);
    fireEvent.change(search(), { target: { value: 'review' } });
    rerender(<Harness active="claims" items={sections.slice(0, 3)} />);
    expect(screen.queryByTestId('org-tab-claims')).toBeNull();
    expect(screen.getByRole('status').textContent).toContain(
      'No sections match',
    );
  });
});

describe('mobile drawer', () => {
  beforeEach(() => {
    mobile = true;
  });
  it('names current section, selects current too, returns focus and reopens empty', async () => {
    const user = userEvent.setup();
    const change = vi.fn();
    render(<Harness onChange={change} />);
    const launcher = screen.getByTestId('org-section-launcher');
    expect(launcher.textContent).toContain('Events (3)');
    expect(screen.queryByRole('tablist')).toBeNull();
    await user.click(launcher);
    await waitFor(() => expect(document.activeElement).toBe(search()));
    await user.type(search(), 'schedule');
    expect(
      screen
        .getByTestId('org-section-mobile-events')
        .getAttribute('aria-current'),
    ).toBe('page');
    await user.click(screen.getByTestId('org-section-mobile-events'));
    expect(change).toHaveBeenCalledWith('events');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(launcher);
    await user.click(launcher);
    expect((search() as HTMLInputElement).value).toBe('');
  });
  it('does not select or close when Enter commits IME input', async () => {
    const user = userEvent.setup();
    const change = vi.fn();
    render(<Harness onChange={change} />);
    await user.click(screen.getByTestId('org-section-launcher'));
    fireEvent.change(search(), { target: { value: 'members' } });
    fireEvent.keyDown(search(), { key: 'Enter', isComposing: true });
    expect(change).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeTruthy();
  });
  it('Escape clears first, then dismisses without selection', async () => {
    const user = userEvent.setup();
    const change = vi.fn();
    render(<Harness onChange={change} />);
    await user.click(screen.getByTestId('org-section-launcher'));
    await user.type(search(), 'missing');
    await user.keyboard('{Escape}');
    expect((search() as HTMLInputElement).value).toBe('');
    expect(screen.getByRole('dialog')).toBeTruthy();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(change).not.toHaveBeenCalled();
  });
  it('Enter chooses a genuine result and closes', async () => {
    const user = userEvent.setup();
    const change = vi.fn();
    render(<Harness onChange={change} />);
    await user.click(screen.getByTestId('org-section-launcher'));
    await user.type(search(), 'members{Enter}');
    expect(change).toHaveBeenCalledWith('users');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByTestId('org-section-launcher').textContent).toContain(
      'Users (8)',
    );
  });
  it('includes pending count in the current section launcher', () => {
    render(<Harness active="claims" />);
    expect(screen.getByTestId('org-section-launcher').textContent).toContain(
      'Claims (4)',
    );
  });
  it('uses neutral unsupported selection and permits recovery', async () => {
    const user = userEvent.setup();
    render(<Harness active="untrusted" />);
    expect(screen.getByTestId('org-section-launcher').textContent).toContain(
      'Choose section',
    );
    await user.click(screen.getByTestId('org-section-launcher'));
    await user.click(screen.getByTestId('org-section-mobile-users'));
    expect(screen.getByTestId('org-section-launcher').textContent).toContain(
      'Users (8)',
    );
  });
  it('resets ephemeral state on organization change', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Harness />);
    await user.click(screen.getByTestId('org-section-launcher'));
    await user.type(search(), 'members');
    rerender(<Harness id={2} />);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await user.click(screen.getByTestId('org-section-launcher'));
    expect((search() as HTMLInputElement).value).toBe('');
  });
  it('closes drawer at desktop without remounting or losing panel state', async () => {
    const user = userEvent.setup();
    const mount = vi.fn();
    render(<Harness onMount={mount} />);
    const panel = screen.getByLabelText('Local edit');
    fireEvent.change(panel, { target: { value: 'retained edit' } });
    await user.click(screen.getByTestId('org-section-launcher'));
    resize(false);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByLabelText('Local edit')).toBe(panel);
    expect((panel as HTMLInputElement).value).toBe('retained edit');
    expect(mount).toHaveBeenCalledTimes(1);
    resize(true);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('settings navigation', () => {
  const entries = [
    {
      value: 'discord',
      label: 'Discord',
      keywords: ['guild'],
      group: 'Organization',
    },
    {
      value: 'defaults-ready',
      label: 'Ready check',
      keywords: ['rsvp'],
      group: 'New Event Defaults',
    },
  ];

  it('hides the settings group without access', () => {
    render(<Harness />);
    expect(screen.queryByTestId('org-settings-button')).toBeNull();
  });

  it('opens settings from the sidebar entry', () => {
    const onOpen = vi.fn();
    render(<Harness settings={{ entries, onOpen }} />);
    fireEvent.click(screen.getByTestId('org-settings-button'));
    expect(onOpen).toHaveBeenCalledWith(undefined);
  });

  it('lists matching settings sections and opens the chosen one', () => {
    const onOpen = vi.fn();
    render(<Harness settings={{ entries, onOpen }} />);
    fireEvent.change(search(), { target: { value: 'guild' } });
    expect(screen.getByRole('status').textContent).toBe('1 matching section');
    expect(screen.queryByTestId('org-section-search-empty')).toBeNull();
    expect(screen.queryByTestId('org-settings-nav-defaults-ready')).toBeNull();
    fireEvent.click(screen.getByTestId('org-settings-nav-discord'));
    expect(onOpen).toHaveBeenCalledWith('discord');
    expect((search() as HTMLInputElement).value).toBe('');
  });

  it('Enter opens the first settings match when no section matches', () => {
    const onOpen = vi.fn();
    render(<Harness settings={{ entries, onOpen }} />);
    fireEvent.change(search(), { target: { value: 'rsvp' } });
    fireEvent.keyDown(search(), { key: 'Enter' });
    expect(onOpen).toHaveBeenCalledWith('defaults-ready');
  });

  it('hides the settings group when nothing in it matches', () => {
    render(<Harness settings={{ entries, onOpen: vi.fn() }} />);
    fireEvent.change(search(), { target: { value: 'roster' } });
    expect(screen.queryByTestId('org-settings-button')).toBeNull();
  });

  it('opens a settings section from the mobile drawer and closes it', async () => {
    mobile = true;
    const user = userEvent.setup();
    const onOpen = vi.fn();
    render(<Harness settings={{ entries, onOpen }} />);
    await user.click(screen.getByTestId('org-section-launcher'));
    await user.type(search(), 'discord');
    await user.click(screen.getByTestId('org-settings-nav-discord'));
    expect(onOpen).toHaveBeenCalledWith('discord');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
