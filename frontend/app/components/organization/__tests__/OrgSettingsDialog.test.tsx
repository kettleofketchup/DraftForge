// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import { I18nextProvider } from 'react-i18next';
import { createMemoryRouter, RouterProvider, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SAVE_STUCK_MS } from '~/components/patterns/settingsSaveBar';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/components/user/types';
import { status as membershipStatus } from '~/features/discord-membership-sync/__tests__/fixtures';
import { createI18nInstance } from '~/i18n/config';
import { useUserStore } from '~/store/userStore';
import { seedOrganizationQuery } from '~/test-utils/organizationQuery';
import type { OrganizationType } from '../schemas';
vi.mock('~/features/discord-membership-sync/api', () => ({
  getMembershipSync: vi.fn(async () => membershipStatus),
  patchMembershipSync: vi.fn(),
  reconcileMembershipSync: vi.fn(),
}));

const updateOrganization = vi.hoisted(() => vi.fn());
const mutateAsync = vi.hoisted(() => vi.fn());
const toastError = vi.hoisted(() => vi.fn());
const toastSuccess = vi.hoisted(() => vi.fn());
const toastWarning = vi.hoisted(() => vi.fn());
const staffPlacementEnabled = vi.hoisted(() => vi.fn());

const defaults = vi.hoisted(() => ({
  id: 3,
  organization: 7,
  tournament_name: 'Weekly Cup',
  tournament_type: 'double_elimination',
  game_type: 1,
  draft_type: 'shuffle',
  people_per_team: 5,
  number_of_teams: null,
  timezone: 'America/New_York',
  game_mode: 'normal',
  max_players: null,
  auto_approve: false,
  auto_confirm: false,
  discord_create_event: false,
  discord_sync_signups: false,
  discord_event_title: '',
  discord_event_description: '',
  discord_event_info: '',
  discord_signup_reminder: false,
  discord_signup_reminder_hours: 24,
  discord_confirm_attendance: false,
  discord_confirm_attendance_hours: 2,
  discord_profile_reminder: false,
  discord_profile_reminder_hours: 24,
  discord_mark_interested: false,
  discord_post_signups: false,
  discord_post_signups_channel_id: '',
  discord_announcement: false,
  discord_announcement_channel_id: '',
  discord_announcement_hours: 24,
  discord_announcement_role_ids: [],
  discord_signup_role_ids: [],
  discord_start_mention: false,
  discord_start_mention_minutes: 30,
  discord_start_mention_scope: 'main',
  draft_timer_enabled: true,
  draft_grace_time_ms: 20000,
  draft_reserve_time_ms: 40000,
  draft_timeout_action: 'skip_turn',
  hero_timer_enabled: true,
  hero_grace_time_ms: 25000,
  hero_reserve_time_ms: 60000,
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  updateOrganization,
  getOrgEventDefaults: vi.fn(async () => defaults),
}));
vi.mock('~/features/discord-connect/api', () => ({
  getDiscordBotStatus: vi.fn().mockResolvedValue({
    has_bot: false,
    reason: 'no_server_configured',
    guild_name: null,
  }),
  getDiscordInstallLink: vi.fn(),
}));
vi.mock('~/features/discord-server-management/api', async (importOriginal) => ({
  ...(await importOriginal<
    typeof import('~/features/discord-server-management/api')
  >()),
  getServerManagement: vi.fn(async () =>
    (
      await import('~/features/discord-server-management/__tests__/fixtures')
    ).config({
      state: 'enabled',
      enabled: true,
      viewer: { can_manage: false },
    }),
  ),
}));
vi.mock('~/features/discord-permissions/api', async (importOriginal) => ({
  ...(await importOriginal<
    typeof import('~/features/discord-permissions/api')
  >()),
  getOrgManagementChecks: vi.fn(async () => ({ guild_id: null, checks: [] })),
  postOrgPermissionChecks: vi.fn(async () => ({ guild_id: null, checks: [] })),
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getDiscordChannels: vi.fn(async () => []),
  getDiscordRoles: vi.fn(async () => []),
}));
vi.mock('~/hooks/useEvent', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/hooks/useEvent')>()),
  useUpdateOrgDefaultsMutation: () => ({ mutateAsync, isPending: false }),
}));
vi.mock('../tabs/orgSettings/StaffPlacementSection', () => ({
  useStaffPlacementSection: (_id: number, enabled: boolean) => {
    staffPlacementEnabled(enabled);
    return {
      content: <div data-testid="staff-placement-stub" />,
      unit: undefined,
    };
  },
}));
vi.mock('~/components/admin-team', () => ({
  AdminTeamSection: () => <div data-testid="admin-team-section" />,
}));
// Heavy fields these tests never use; rendering them timed tests out under load.
vi.mock('~/components/events/form/sections/EventTournamentFields', () => ({
  EventTournamentFields: () => null,
}));
vi.mock('~/components/events/form/fields/TimezoneField', () => ({
  TimezoneField: () => null,
}));
vi.mock('~/components/events/ReadyCheckConfigSection', () => ({
  ReadyCheckConfigSection: () => null,
}));

vi.mock('sonner', () => ({
  toast: { error: toastError, success: toastSuccess, warning: toastWarning },
}));

import * as api from '~/components/api/api';
import * as dsmApi from '~/features/discord-server-management/api';
import { useOrgSettingsParam } from '../hooks/useOrgSettingsParam';
import { OrgSettingsDialog } from '../OrgSettingsDialog';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => undefined;
Element.prototype.scrollIntoView ??= () => undefined;

const VIEWER = 5;

const ORG = {
  pk: 7,
  name: 'Org',
  description: '',
  logo: '',
  discord_link: '',
  discord_server_id: '',
  rules_template: '',
  timezone: 'America/New_York',
  members_private: false,
  owner_id: 1,
  admin_ids: [VIEWER],
  staff_ids: [],
  members_viewer_pk: VIEWER,
} as unknown as OrganizationType;

const onOpenChangeSpy = vi.fn();

let setOrgForTest: (org: OrganizationType) => void = () => undefined;

function Harness({
  initialOrganization,
  initialSection = null,
}: {
  initialOrganization: OrganizationType;
  initialSection?: string | null;
}): ReactNode {
  const [organization, setOrganization] = useState(initialOrganization);
  setOrgForTest = setOrganization;
  const [open, setOpen] = useState(true);
  const [section, setSection] = useState<string | null>(initialSection);
  return (
    <>
      <OrgSettingsDialog
        organization={organization}
        open={open}
        section={section}
        onSectionChange={setSection}
        onOpenChange={(next) => {
          onOpenChangeSpy(next);
          setOpen(next);
        }}
      />
      <button
        type="button"
        data-testid="reopen"
        onClick={() => setOpen(true)}
      />
    </>
  );
}

let client: QueryClient;
const i18n = createI18nInstance('en');

function wrap(node: ReactNode, entries = ['/org']) {
  const router = createMemoryRouter([{ path: '*', element: node }], {
    initialEntries: entries,
    initialIndex: entries.length - 1,
  });
  return {
    router,
    ui: (
      <QueryClientProvider client={client}>
        <I18nextProvider i18n={i18n}>
          <TooltipProvider>
            <RouterProvider router={router} />
          </TooltipProvider>
        </I18nextProvider>
      </QueryClientProvider>
    ),
  };
}

function renderDialog(
  initialSection: string | null = null,
  organization: OrganizationType = ORG,
) {
  seedOrganizationQuery(client, organization);
  const utils = render(
    wrap(
      <Harness
        initialOrganization={organization}
        initialSection={initialSection}
      />,
    ).ui,
  );
  return {
    ...utils,
    rerenderWith: (next: OrganizationType) => act(() => setOrgForTest(next)),
  };
}

function UrlHarness(): ReactNode {
  const param = useOrgSettingsParam({ settled: true, canOpen: true });
  const location = useLocation();
  return (
    <>
      <span data-testid="url">{`${location.pathname}${location.search}`}</span>
      {param.open ? (
        <OrgSettingsDialog
          organization={ORG}
          open
          section={param.section}
          onSectionChange={param.setSection}
          onOpenChange={(next) => {
            if (!next) param.close();
          }}
        />
      ) : (
        <button
          type="button"
          data-testid="closed"
          onClick={() => param.openSettings()}
        />
      )}
    </>
  );
}

function renderUrlDialog() {
  seedOrganizationQuery(client, ORG);
  const { router, ui } = wrap(<UrlHarness />, [
    '/org',
    '/org?settings=general',
  ]);
  render(ui);
  return router;
}
const url = () => screen.getByTestId('url').textContent;

const tab = (value: string) => screen.getByTestId(`org-settings-tab-${value}`);
const isActive = (value: string) =>
  tab(value).getAttribute('data-state') === 'active';

// The defaults fields mount only once the form holds the loaded values.
async function defaultsLoaded() {
  fireEvent.mouseDown(tab('defaults-rosters'), { button: 0 });
  await screen.findByTestId('org-defaults-max-players-input');
}

function editBoth() {
  fireEvent.change(screen.getByTestId('org-name-input'), {
    target: { value: 'Renamed' },
  });
  fireEvent.change(screen.getByTestId('org-defaults-max-players-input'), {
    target: { value: '12' },
  });
}

beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useUserStore.setState({
    currentUser: { pk: VIEWER, username: 'viewer' } as UserType,
  });
  updateOrganization.mockReset().mockResolvedValue({});
  mutateAsync.mockReset().mockResolvedValue({});
  toastError.mockReset();
  toastSuccess.mockReset();
  toastWarning.mockReset();
  staffPlacementEnabled.mockReset();
  vi.mocked(api.getOrgEventDefaults).mockClear();
  vi.mocked(dsmApi.getServerManagement).mockClear();
  onOpenChangeSpy.mockReset();
});
afterEach(cleanup);

describe('OrgSettingsDialog', () => {
  it('Discord membership settings do not introduce a nested form', async () => {
    renderDialog('discord');
    expect(
      await screen.findByTestId('membership-sync-panel'),
    ).toBeInTheDocument();
    expect(document.querySelector('form form')).toBeNull();
    expect(screen.getByTestId('membership-sync-toggle')).toHaveAttribute(
      'type',
      'button',
    );
    expect(screen.getByTestId('membership-sync-reconcile')).toHaveAttribute(
      'type',
      'button',
    );
    expect(
      screen.getByText(/switching servers reconciles membership/),
    ).toBeInTheDocument();
    await defaultsLoaded();
  });
  it('the Discord defaults section reads the loaded organization instead of fetching it', async () => {
    renderDialog();
    await defaultsLoaded();
    fireEvent.mouseDown(tab('defaults-discord'), { button: 0 });
    await waitFor(() => expect(isActive('defaults-discord')).toBe(true));
    await screen.findByTestId('discord-subsection-server-event');
  });
  it('admin sees the three group headings and every section in order', async () => {
    renderDialog();
    expect(screen.getByTestId('org-settings-modal')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: 'Organization Settings' }),
    ).toBeInTheDocument();
    const sidebar = screen.getByTestId('org-settings-sidebar');
    expect(
      within(sidebar)
        .getAllByRole('group')
        .map((g) => g.getAttribute('aria-labelledby'))
        .map((id) => (id ? document.getElementById(id)?.textContent : null)),
    ).toEqual(['Organization', 'Discord', 'New Event Defaults']);
    expect(
      within(sidebar)
        .getAllByRole('tab')
        .map((t) => t.getAttribute('data-testid')),
    ).toEqual([
      'org-settings-tab-general',
      'org-settings-tab-members',
      'org-settings-tab-rules',
      'org-settings-tab-admins',
      'org-settings-tab-appearance',
      'org-settings-tab-staff-placement',
      'org-settings-tab-signup-records',
      'org-settings-tab-surveys',
      'org-settings-tab-api-access',
      'org-settings-tab-discord',
      'org-settings-tab-discord-server-management',
      'org-settings-tab-defaults-event',
      'org-settings-tab-defaults-tournament',
      'org-settings-tab-defaults-lobby',
      'org-settings-tab-defaults-approval',
      'org-settings-tab-defaults-rosters',
      'org-settings-tab-defaults-discord',
      'org-settings-tab-defaults-ready',
    ]);
    expect(staffPlacementEnabled).not.toHaveBeenCalledWith(true);
    await defaultsLoaded();
  });

  it('saving an invalid field opens and marks its section', async () => {
    renderDialog();
    await defaultsLoaded();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: '' },
    });
    fireEvent.mouseDown(tab('rules'), { button: 0 });
    fireEvent.click(await screen.findByTestId('org-settings-save'));
    await waitFor(() => expect(isActive('general')).toBe(true));
    expect(tab('general')).toHaveAttribute('data-invalid');
    expect(updateOrganization).not.toHaveBeenCalled();
  });

  it('opens on the requested section; an unknown section falls back to general', async () => {
    const first = renderDialog('staff-placement');
    expect(isActive('staff-placement')).toBe(true);
    expect(screen.getByTestId('staff-placement-stub')).toBeVisible();
    await defaultsLoaded();
    first.unmount();

    renderDialog('nope');
    expect(isActive('general')).toBe(true);
    await defaultsLoaded();
  });

  it('every event defaults section can be opened', async () => {
    renderDialog();
    await defaultsLoaded();
    for (const value of [
      'defaults-tournament',
      'defaults-lobby',
      'defaults-approval',
      'defaults-discord',
      'defaults-ready',
    ]) {
      fireEvent.mouseDown(tab(value), { button: 0 });
      await waitFor(() => expect(isActive(value)).toBe(true));
    }
  });

  it('save bar appears after an edit and Save calls each dirty endpoint', async () => {
    renderDialog();
    await defaultsLoaded();
    expect(screen.queryByTestId('org-settings-save-bar')).toBeNull();

    editBoth();
    fireEvent.click(await screen.findByTestId('org-settings-save'));

    await waitFor(() =>
      expect(updateOrganization).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ name: 'Renamed' }),
      ),
    );
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled());
    expect(mutateAsync.mock.calls[0][0]).toMatchObject({
      id: 3,
      data: { max_players: 12 },
    });
    await waitFor(() =>
      expect(screen.queryByTestId('org-settings-save-bar')).toBeNull(),
    );
  });

  it('profile save refetch keeps a dirty event-defaults form dirty', async () => {
    mutateAsync.mockRejectedValue(new Error('boom'));
    renderDialog();
    await defaultsLoaded();

    editBoth();
    fireEvent.click(await screen.findByTestId('org-settings-save'));
    await waitFor(() => expect(updateOrganization).toHaveBeenCalled());
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Failed to update defaults'),
    );
    expect(toastWarning).toHaveBeenCalledTimes(1);

    const fetches = vi.mocked(api.getOrgEventDefaults).mock.calls.length;
    vi.mocked(api.getOrgEventDefaults).mockResolvedValueOnce({
      ...defaults,
      max_players: 30,
    } as unknown as Awaited<ReturnType<typeof api.getOrgEventDefaults>>);
    await act(() =>
      client.invalidateQueries({ queryKey: ['org-event-defaults', 7] }),
    );
    await waitFor(() =>
      expect(vi.mocked(api.getOrgEventDefaults).mock.calls.length).toBe(
        fetches + 1,
      ),
    );

    expect(screen.getByTestId('org-defaults-max-players-input')).toHaveValue(
      12,
    );
    expect(screen.getByTestId('org-settings-save-bar')).toBeInTheDocument();
  });

  it('closing while dirty asks to discard; Cancel keeps edits; Discard closes', async () => {
    renderDialog();
    await defaultsLoaded();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'Renamed' },
    });
    await screen.findByTestId('org-settings-save-bar');

    fireEvent.click(screen.getByTestId('dialog-close-button'));
    expect(
      await screen.findByText('Discard unsaved changes?'),
    ).toBeInTheDocument();
    expect(onOpenChangeSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('org-settings-discard-cancel'));
    await waitFor(() =>
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull(),
    );
    expect(screen.getByTestId('org-settings-modal')).toBeInTheDocument();
    expect(screen.getByTestId('org-name-input')).toHaveValue('Renamed');

    fireEvent.click(screen.getByTestId('dialog-close-button'));
    fireEvent.click(await screen.findByTestId('org-settings-discard-confirm'));
    await waitFor(() => expect(onOpenChangeSpy).toHaveBeenCalledWith(false));
    await waitFor(() =>
      expect(screen.queryByTestId('org-settings-modal')).toBeNull(),
    );
  });

  it('closing a clean dialog closes without asking', async () => {
    renderDialog();
    await defaultsLoaded();
    fireEvent.click(screen.getByTestId('dialog-close-button'));
    expect(onOpenChangeSpy).toHaveBeenCalledWith(false);
    expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
  });

  it('Admin Team mounts lazily', async () => {
    renderDialog();
    expect(screen.queryByTestId('admin-team-section')).toBeNull();
    fireEvent.mouseDown(tab('admins'), { button: 0 });
    expect(isActive('admins')).toBe(true);
    expect(screen.getByTestId('admin-team-section')).toBeInTheDocument();
    await defaultsLoaded();
  });

  it('renders nothing and fetches no settings for staff of an org that never set up server management', async () => {
    renderDialog(null, {
      ...ORG,
      admin_ids: [],
      staff_ids: [VIEWER],
    } as OrganizationType);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId('org-settings-modal')).toBeNull();
    expect(api.getOrgEventDefaults).not.toHaveBeenCalled();
    expect(staffPlacementEnabled).not.toHaveBeenCalledWith(true);
    expect(dsmApi.getServerManagement).not.toHaveBeenCalled();
  });

  describe('staff while server management is enabled', () => {
    const STAFF_ORG = {
      ...ORG,
      admin_ids: [],
      staff_ids: [VIEWER],
      discord_management_state: 'enabled',
    } as OrganizationType;
    const tabIds = () =>
      within(screen.getByTestId('org-settings-sidebar'))
        .getAllByRole('tab')
        .map((t) => t.getAttribute('data-testid'));

    it('opens with no section param on server management only, without a save bar', async () => {
      renderDialog(null, STAFF_ORG);
      expect(screen.getByTestId('org-settings-modal')).toBeInTheDocument();
      expect(tabIds()).toEqual(['org-settings-tab-discord-server-management']);
      expect(isActive('discord-server-management')).toBe(true);
      expect(screen.queryByTestId('org-settings-tab-admins')).toBeNull();
      expect(await screen.findByTestId('org-dsm-setup')).toBeInTheDocument();
      expect(dsmApi.getServerManagement).toHaveBeenCalledWith(7);
      expect(screen.queryByTestId('org-settings-save-bar')).toBeNull();
      expect(api.getOrgEventDefaults).not.toHaveBeenCalled();
      expect(staffPlacementEnabled).not.toHaveBeenCalledWith(true);
    });

    it('falls back to server management when the requested section is not visible', async () => {
      renderDialog('general', STAFF_ORG);
      expect(isActive('discord-server-management')).toBe(true);
      expect(screen.queryByTestId('org-name-input')).toBeNull();
      await screen.findByTestId('org-dsm-setup');
    });
  });

  it('after a successful save, closing does not prompt and success toasts once', async () => {
    renderDialog();
    await defaultsLoaded();
    editBoth();
    fireEvent.click(await screen.findByTestId('org-settings-save'));
    await waitFor(() =>
      expect(screen.queryByTestId('org-settings-save-bar')).toBeNull(),
    );
    expect(toastSuccess).toHaveBeenCalledTimes(1);
    expect(toastSuccess).toHaveBeenCalledWith('Settings saved');

    fireEvent.click(screen.getByTestId('dialog-close-button'));
    expect(onOpenChangeSpy).toHaveBeenCalledWith(false);
    expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
  });

  it('Discard then reopen shows the saved server values', async () => {
    renderDialog();
    await defaultsLoaded();
    editBoth();
    fireEvent.click(screen.getByTestId('dialog-close-button'));
    fireEvent.click(await screen.findByTestId('org-settings-discard-confirm'));
    await waitFor(() =>
      expect(screen.queryByTestId('org-settings-modal')).toBeNull(),
    );

    fireEvent.click(screen.getByTestId('reopen'));
    await defaultsLoaded();
    expect(screen.getByTestId('org-name-input')).toHaveValue('Org');
    expect(screen.getByTestId('org-defaults-max-players-input')).toHaveValue(
      null,
    );
    expect(screen.queryByTestId('org-settings-save-bar')).toBeNull();
    expect(updateOrganization).not.toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('does not close while a save is in flight', async () => {
    let release: () => void = () => undefined;
    updateOrganization.mockImplementation(
      () => new Promise<object>((resolve) => (release = () => resolve({}))),
    );
    renderDialog();
    await defaultsLoaded();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'Renamed' },
    });
    fireEvent.click(await screen.findByTestId('org-settings-save'));
    await waitFor(() => expect(updateOrganization).toHaveBeenCalled());

    fireEvent.click(screen.getByTestId('dialog-close-button'));
    expect(onOpenChangeSpy).not.toHaveBeenCalled();
    expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
    expect(screen.getByTestId('org-settings-modal')).toBeInTheDocument();

    release();
    await waitFor(() =>
      expect(screen.queryByTestId('org-settings-save-bar')).toBeNull(),
    );
  });

  it('closing is allowed again once a save has hung past the timeout', async () => {
    updateOrganization.mockImplementation(() => new Promise<object>(() => {}));
    renderDialog();
    await defaultsLoaded();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'Renamed' },
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      fireEvent.click(await screen.findByTestId('org-settings-save'));
      await waitFor(() => expect(updateOrganization).toHaveBeenCalled());

      await act(() => vi.advanceTimersByTimeAsync(SAVE_STUCK_MS - 500));
      fireEvent.click(screen.getByTestId('dialog-close-button'));
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
      expect(screen.queryByText('Still saving…')).toBeNull();

      await act(() => vi.advanceTimersByTimeAsync(1000));
      expect(screen.getByText('Still saving…')).toBeInTheDocument();
      fireEvent.click(screen.getByTestId('dialog-close-button'));
      expect(
        await screen.findByText('Discard unsaved changes?'),
      ).toBeInTheDocument();
      fireEvent.click(screen.getByTestId('org-settings-discard-confirm'));
      await waitFor(() => expect(onOpenChangeSpy).toHaveBeenCalledWith(false));
    } finally {
      vi.useRealTimers();
    }
  });

  describe('lazy loading', () => {
    it('opening on General fetches neither defaults nor staff settings', async () => {
      renderDialog();
      await new Promise((r) => setTimeout(r, 20));
      expect(api.getOrgEventDefaults).not.toHaveBeenCalled();
      expect(staffPlacementEnabled).not.toHaveBeenCalledWith(true);
    });

    it('visiting a defaults section fetches the defaults', async () => {
      renderDialog();
      fireEvent.mouseDown(tab('defaults-event'), { button: 0 });
      await waitFor(() => expect(api.getOrgEventDefaults).toHaveBeenCalled());
      expect(staffPlacementEnabled).not.toHaveBeenCalledWith(true);
    });

    it('visiting staff placement enables its fetch', async () => {
      renderDialog();
      fireEvent.mouseDown(tab('staff-placement'), { button: 0 });
      await waitFor(() =>
        expect(staffPlacementEnabled).toHaveBeenCalledWith(true),
      );
      expect(api.getOrgEventDefaults).not.toHaveBeenCalled();
    });

    it('stays loaded after leaving the section', async () => {
      renderDialog();
      await defaultsLoaded();
      fireEvent.mouseDown(tab('general'), { button: 0 });
      editBoth();
      expect(screen.getByTestId('org-settings-save-bar')).toBeInTheDocument();
      expect(screen.getByTestId('org-defaults-max-players-input')).toHaveValue(
        12,
      );
    });
  });

  describe('history navigation with unsaved edits', () => {
    const dirty = async () => {
      fireEvent.change(await screen.findByTestId('org-name-input'), {
        target: { value: 'Renamed' },
      });
      await screen.findByTestId('org-settings-save-bar');
    };

    it('Back asks to discard; Cancel keeps the modal and edits', async () => {
      const router = renderUrlDialog();
      await dirty();
      await act(() => router.navigate(-1));
      expect(
        await screen.findByText('Discard unsaved changes?'),
      ).toBeInTheDocument();
      expect(url()).toBe('/org?settings=general');

      fireEvent.click(screen.getByTestId('org-settings-discard-cancel'));
      await waitFor(() =>
        expect(screen.queryByText('Discard unsaved changes?')).toBeNull(),
      );
      expect(screen.getByTestId('org-name-input')).toHaveValue('Renamed');
      expect(url()).toBe('/org?settings=general');
    });

    it('Back then Discard leaves the page', async () => {
      const router = renderUrlDialog();
      await dirty();
      await act(() => router.navigate(-1));
      fireEvent.click(
        await screen.findByTestId('org-settings-discard-confirm'),
      );
      await waitFor(() => expect(screen.getByTestId('closed')).toBeVisible());
      expect(url()).toBe('/org');
    });

    it('changing only the section is not blocked', async () => {
      renderUrlDialog();
      await dirty();
      fireEvent.mouseDown(tab('rules'), { button: 0 });
      await waitFor(() => expect(url()).toBe('/org?settings=rules'));
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
      expect(screen.getByTestId('org-name-input')).toHaveValue('Renamed');
    });

    it('closing with the X prompts once and Discard closes without a second prompt', async () => {
      renderUrlDialog();
      await dirty();
      fireEvent.click(screen.getByTestId('dialog-close-button'));
      fireEvent.click(
        await screen.findByTestId('org-settings-discard-confirm'),
      );
      await waitFor(() => expect(screen.getByTestId('closed')).toBeVisible());
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
      expect(url()).toBe('/org');
    });

    it('opened by our own push: Discard on close leaves history as it began', async () => {
      const { router, ui } = wrap(<UrlHarness />, ['/start', '/org']);
      render(ui);
      fireEvent.click(screen.getByTestId('closed'));
      await dirty();
      expect(url()).toBe('/org?settings=');
      fireEvent.click(screen.getByTestId('dialog-close-button'));
      fireEvent.click(
        await screen.findByTestId('org-settings-discard-confirm'),
      );
      await waitFor(() => expect(screen.getByTestId('closed')).toBeVisible());
      expect(url()).toBe('/org');
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
      await act(() => router.navigate(-1));
      expect(url()).toBe('/start');
    });

    it('Back with no edits is not blocked', async () => {
      const router = renderUrlDialog();
      await screen.findByTestId('org-name-input');
      await act(() => router.navigate(-1));
      expect(screen.getByTestId('closed')).toBeVisible();
      expect(screen.queryByText('Discard unsaved changes?')).toBeNull();
    });
  });
});
