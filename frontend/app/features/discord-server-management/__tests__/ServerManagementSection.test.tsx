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
import { AxiosError, AxiosHeaders } from 'axios';
import { createRef, type ReactNode } from 'react';
import { toast } from 'sonner';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';
import * as events from '~/components/api/eventsAPI';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/components/user/types';
import * as connectApi from '~/features/discord-connect/api';
import * as permissionsApi from '~/features/discord-permissions/api';
import {
  PermissionChecksResponseSchema,
  type PermissionChecksResponse,
} from '~/features/discord-permissions/schemas';
import { useUserStore } from '~/store/userStore';
import * as api from '../api';
import { ConfirmRequiredError } from '../api';
import { ServerManagementErrorSchema } from '../schemas';
import { useServerManagementSection } from '../ServerManagementSection';
import { config } from './fixtures';

vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  getServerManagement: vi.fn(),
  updateServerManagement: vi.fn(),
  setDfRole: vi.fn(),
  addCategory: vi.fn(),
  removeCategory: vi.fn(),
  includeChannel: vi.fn(),
  syncServerManagement: vi.fn(),
  resetServerManagement: vi.fn(),
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getDiscordRoles: vi.fn(),
  getDiscordChannels: vi.fn(),
}));
vi.mock('~/features/discord-permissions/api', () => ({
  getOrgManagementChecks: vi.fn(),
  postOrgManagementChecks: vi.fn(),
  postOrgPermissionChecks: vi.fn(),
  getEventPermissionChecks: vi.fn(),
  postEventPermissionChecks: vi.fn(),
}));
vi.mock('~/features/discord-connect/api', () => ({
  getDiscordBotStatus: vi.fn(),
  getDiscordInstallLink: vi.fn(() => new Promise(() => undefined)),
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

const ORG = 7;
const VIEWER = 5;
const GUILD = '100000000000000001';
const ADMIN_ROLE = '300000000000000001';
const STAFF_ROLE = '300000000000000002';
const CATEGORY = '200000000000000010';
const OK = { status: 'ok', reason: null };
const ALL_BITS = [
  'VIEW_CHANNEL',
  'CONNECT',
  'SPEAK',
  'MOVE_MEMBERS',
  'MUTE_MEMBERS',
  'DEAFEN_MEMBERS',
  'MANAGE_CHANNELS',
  'MANAGE_ROLES',
  'SEND_MESSAGES',
  'READ_MESSAGE_HISTORY',
];
const ADMIN_DEFAULTS = [
  'MANAGE_CHANNELS',
  'VIEW_CHANNEL',
  'CONNECT',
  'SPEAK',
  'MUTE_MEMBERS',
  'DEAFEN_MEMBERS',
  'MOVE_MEMBERS',
  'MANAGE_ROLES',
];
const STAFF_DEFAULTS = [
  'VIEW_CHANNEL',
  'CONNECT',
  'SPEAK',
  'MUTE_MEMBERS',
  'DEAFEN_MEMBERS',
  'MOVE_MEMBERS',
];

function category(overrides: Record<string, unknown> = {}) {
  return {
    id: 11,
    channel_id: CATEGORY,
    name: 'Tournament Category',
    state: 'active',
    origin: 'adopted',
    authorized_permissions: ALL_BITS,
    bits_not_authorized: [],
    excluded_channels: [],
    lobby_channel_id: null,
    last_applied_at: null,
    ...overrides,
  };
}

function configured(overrides: Record<string, unknown> = {}) {
  return config({
    admin_role: {
      id: ADMIN_ROLE,
      name: 'DF Admin',
      origin: 'created',
      missing: false,
      permissions: ADMIN_DEFAULTS,
    },
    staff_role: {
      id: STAFF_ROLE,
      name: 'DF Staff',
      origin: 'adopted',
      missing: false,
      permissions: STAFF_DEFAULTS,
    },
    categories: [category()],
    setup: {
      verified_guild: OK,
      server_bits: OK,
      admin_role: OK,
      staff_role: OK,
      category: OK,
    },
    ...overrides,
  });
}

function checkResult(key: string, extra: Record<string, unknown> = {}) {
  return {
    key,
    action: key.startsWith('category')
      ? 'category_manage'
      : 'server_manage_roles',
    status: 'verified',
    destination: {
      kind: key.startsWith('category') ? 'channel' : 'guild',
      channel_id: key.startsWith('category') ? CATEGORY : null,
      parent_id: null,
      name: null,
      channel_type: null,
      source: key.startsWith('category') ? 'configured' : 'guild',
    },
    required_all: [],
    required_any: [],
    missing: [],
    granted: ALL_BITS,
    effective_permissions: null,
    raw_permissions: null,
    base_granted: ALL_BITS,
    bypass: null,
    blockers: [],
    reason: null,
    checked_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    retry_after_seconds: null,
    refresh_state: 'fresh',
    ...extra,
  };
}

function checksResponse(
  guild: Record<string, unknown> = {},
  cat: Record<string, unknown> = {},
): PermissionChecksResponse {
  return PermissionChecksResponseSchema.parse({
    guild_id: GUILD,
    checks: [
      checkResult('server-manage-roles', guild),
      checkResult('server-manage-channels'),
      checkResult('server-move-members'),
      checkResult(`category-${CATEGORY}`, cat),
    ],
  });
}

function apiError(status: number, body: Record<string, unknown>): AxiosError {
  const data = ServerManagementErrorSchema.parse({
    detail: 'failed',
    errors: null,
    discord_code: null,
    retry_after: null,
    missing: null,
    channels: null,
    confirm: null,
    ...body,
  });
  return new AxiosError('failed', String(status), undefined, undefined, {
    status,
    statusText: 'err',
    headers: {},
    config: { headers: new AxiosHeaders() },
    data,
  });
}

function confirmRequired(confirm: Record<string, unknown>) {
  const body = ServerManagementErrorSchema.parse({
    detail: 'confirm',
    code: 'confirm_required',
    errors: null,
    discord_code: null,
    retry_after: null,
    missing: null,
    channels: null,
    confirm: {
      existing_member_count: null,
      bits_to_clear: null,
      excluded_channels: null,
      replaced_overwrites: null,
      unauthorized_bits: null,
      ...confirm,
    },
  });
  return new ConfirmRequiredError(body, 409);
}

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

let section: { content: ReactNode; unit?: SettingsFormUnit };
const selectSection = vi.fn();
const sectionsRef = createRef<SettingsDialogHandle<string>>() as {
  current: SettingsDialogHandle<string> | null;
};

function Harness(): ReactNode {
  section = useServerManagementSection(ORG, true, sectionsRef);
  return <>{section.content}</>;
}

async function renderSection(cfg = configured()) {
  vi.mocked(api.getServerManagement).mockResolvedValue(cfg);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <Harness />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  await screen.findByTestId('org-dsm-setup');
  return qc;
}

const switchOf = (id: string) => screen.getByTestId(id);

beforeEach(() => {
  sectionsRef.current = {
    selectSection,
    revealField: vi.fn(),
    sectionOfField: vi.fn(),
  } as unknown as SettingsDialogHandle<string>;
  useUserStore.setState({
    currentUser: { pk: VIEWER, username: 'viewer' } as UserType,
  });
  vi.mocked(permissionsApi.getOrgManagementChecks).mockResolvedValue(
    checksResponse(),
  );
  vi.mocked(events.getDiscordRoles).mockResolvedValue([]);
  vi.mocked(events.getDiscordChannels).mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ServerManagementSection', () => {
  it('keeps a denied configuration readable as an alert without mutation controls', async () => {
    vi.mocked(api.getServerManagement).mockRejectedValue(
      apiError(403, { code: 'not_permitted' }),
    );
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <Harness />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('failed');
    expect(screen.queryByTestId('org-dsm-enable')).toBeNull();
    expect(section.unit).toBeUndefined();
  });

  it('reports diagnostics failures without pretending all permissions are verified', async () => {
    vi.mocked(permissionsApi.getOrgManagementChecks).mockRejectedValue(
      new Error('Unavailable'),
    );
    await renderSection();
    expect(await screen.findByTestId('org-dsm-checks-error')).toHaveAttribute(
      'role',
      'alert',
    );
    expect(screen.getByTestId('org-dsm-recheck')).toBeEnabled();
  });

  it('announces a partial sync and exposes its skipped and blocked details', async () => {
    const base = configured();
    await renderSection(
      configured({
        sync: {
          ...base.sync,
          state: 'partial',
          summary: {
            skipped_unverified_link: 2,
            blockers: [{ code: 'role_above_bot' }],
          },
        },
      }),
    );
    expect(screen.getByTestId('org-dsm-sync-status')).toHaveAttribute(
      'role',
      'status',
    );
    expect(screen.getByTestId('org-dsm-sync-status')).toHaveTextContent(
      'problems',
    );
    fireEvent.click(screen.getByTestId('org-dsm-sync-details-toggle'));
    expect(screen.getByTestId('org-dsm-sync-details')).toHaveTextContent(
      '2 with an unverified Discord link',
    );
  });

  it('toggling DF Staff Manage channels sends only that flag set, in flag order', async () => {
    const saved = configured();
    vi.mocked(api.updateServerManagement).mockResolvedValue(saved);
    await renderSection();
    expect(section.unit?.isDirty).toBe(false);
    fireEvent.click(switchOf('org-dsm-perm-staff-MANAGE_CHANNELS'));
    await waitFor(() => expect(section.unit?.isDirty).toBe(true));
    await act(async () => {
      expect(await section.unit!.save()).toBe(true);
    });
    expect(api.updateServerManagement).toHaveBeenCalledWith(ORG, {
      staff_permissions: [
        'MANAGE_CHANNELS',
        'VIEW_CHANNEL',
        'CONNECT',
        'SPEAK',
        'MUTE_MEMBERS',
        'DEAFEN_MEMBERS',
        'MOVE_MEMBERS',
      ],
    });
  });

  it('toggling a flag back clears the dirty state', async () => {
    await renderSection();
    fireEvent.click(switchOf('org-dsm-perm-admin-SPEAK'));
    await waitFor(() => expect(section.unit?.isDirty).toBe(true));
    fireEvent.click(switchOf('org-dsm-perm-admin-SPEAK'));
    await waitFor(() => expect(section.unit?.isDirty).toBe(false));
  });

  it.each([
    ['staff viewer', false],
    ['non-roster site admin', false],
  ])(
    '%s gets a read-only view with no save unit or mutation controls',
    async (_label, canManage) => {
      await renderSection(
        configured({
          viewer: { can_manage: canManage },
          stale: true,
          setup: {
            verified_guild: OK,
            server_bits: { status: 'missing', reason: 'missing: MOVE_MEMBERS' },
            admin_role: OK,
            staff_role: OK,
            category: OK,
          },
        }),
      );
      expect(section.unit).toBeUndefined();
      expect(screen.getByTestId('org-dsm-read-only')).toBeInTheDocument();
      for (const id of [
        'org-dsm-upgrade',
        'org-dsm-sync-now',
        'org-dsm-reset',
        'org-dsm-role-admin-replace',
        'org-dsm-role-staff-replace',
        'org-dsm-category-create',
        'org-dsm-category-adopt',
        'org-dsm-category-remove-11',
      ])
        expect(screen.queryByTestId(id)).toBeNull();
      expect(switchOf('org-dsm-enable')).toBeDisabled();
      expect(switchOf('org-dsm-perm-admin-VIEW_CHANNEL')).toBeDisabled();
      expect(screen.getByTestId('org-dsm-role-admin-name')).toBeDisabled();
    },
  );

  it('keeps team lobby controls out of settings', async () => {
    await renderSection(
      configured({
        categories: [category({ lobby_channel_id: '200000000000000011' })],
      }),
    );
    expect(screen.queryByTestId('org-dsm-category-lobby-11')).toBeNull();
    expect(screen.queryByText(/Lobby/)).toBeNull();
  });

  it('keeps Enable disabled until the setup checklist is complete', async () => {
    await renderSection(
      configured({
        categories: [],
        setup: {
          verified_guild: OK,
          server_bits: OK,
          admin_role: OK,
          staff_role: OK,
          category: { status: 'missing', reason: 'not_set' },
        },
      }),
    );
    expect(switchOf('org-dsm-enable')).toBeDisabled();
    expect(screen.getByTestId('org-dsm-enable-reason')).toHaveTextContent(
      'At least one category',
    );
    cleanup();
    await renderSection();
    expect(switchOf('org-dsm-enable')).toBeEnabled();
    fireEvent.click(switchOf('org-dsm-enable'));
    vi.mocked(api.updateServerManagement).mockResolvedValue(
      configured({ state: 'enabled', enabled: true }),
    );
    await act(async () => {
      await section.unit!.save();
    });
    expect(api.updateServerManagement).toHaveBeenCalledWith(ORG, {
      enabled: true,
    });
  });

  it('disable asks for confirm with the revoke copy', async () => {
    await renderSection(configured({ state: 'enabled', enabled: true }));
    fireEvent.click(switchOf('org-dsm-enable'));
    const dialog = await screen.findByTestId('org-dsm-disable-dialog');
    expect(dialog).toHaveTextContent(
      'DraftForge will remove DF Admin and DF Staff from everyone. Channels and permissions stay.',
    );
    expect(section.unit?.isDirty).toBe(false);
    fireEvent.click(screen.getByTestId('org-dsm-disable-confirm'));
    await waitFor(() => expect(section.unit?.isDirty).toBe(true));
  });

  it('shows the adopt confirm on confirm_required and lists bits for a role with permissions', async () => {
    vi.mocked(events.getDiscordRoles).mockResolvedValue([
      {
        id: '300000000000000009',
        name: 'Casters',
        color: 0,
        mentionable: false,
        position: 3,
        permissions: '8192',
        above_bot: false,
      },
    ]);
    vi.mocked(api.setDfRole)
      .mockRejectedValueOnce(
        confirmRequired({
          existing_member_count: 12,
          bits_to_clear: ['MANAGE_MESSAGES'],
        }),
      )
      .mockResolvedValueOnce(configured());
    await renderSection(
      configured({
        staff_role: {
          id: null,
          name: 'DF Staff',
          origin: null,
          missing: false,
          permissions: STAFF_DEFAULTS,
        },
      }),
    );
    fireEvent.click(screen.getByTestId('org-dsm-role-staff-use-existing'));
    const row = await screen.findByTestId(
      'org-dsm-adopt-role-300000000000000009',
    );
    expect(screen.getByText(/has server-wide permissions/)).toBeInTheDocument();
    expect(row).toBeEnabled();
    fireEvent.click(row);
    const dialog = await screen.findByTestId('org-dsm-adopt-dialog');
    expect(dialog).toHaveTextContent(
      '12 members already have this role. DraftForge becomes the authority for it: it removes the role from anyone who is not staff on this org roster and adds it to rostered staff with a verified Discord link.',
    );
    expect(dialog).toHaveTextContent(
      "Adopt and clear this role's server-wide permissions",
    );
    expect(
      within(dialog).getByTestId('org-dsm-adopt-clear-bits'),
    ).toHaveTextContent(
      'DraftForge will clear these server-wide permissions from the role: Manage Messages.',
    );
    expect(api.setDfRole).toHaveBeenLastCalledWith(ORG, {
      which: 'staff',
      mode: 'adopt',
      role_id: '300000000000000009',
      clear_permissions: true,
      confirm: false,
    });
    fireEvent.click(screen.getByTestId('org-dsm-adopt-confirm'));
    await waitFor(() =>
      expect(api.setDfRole).toHaveBeenLastCalledWith(ORG, {
        which: 'staff',
        mode: 'adopt',
        role_id: '300000000000000009',
        clear_permissions: true,
        confirm: true,
      }),
    );
  });

  it('lists roles above the bot disabled with the drag instruction', async () => {
    vi.mocked(events.getDiscordRoles).mockResolvedValue([
      {
        id: '300000000000000008',
        name: 'Moderators',
        color: 0,
        mentionable: false,
        position: 20,
        permissions: '0',
        above_bot: true,
      },
    ]);
    await renderSection(
      configured({
        admin_role: {
          id: null,
          name: 'DF Admin',
          origin: null,
          missing: false,
          permissions: ADMIN_DEFAULTS,
        },
      }),
    );
    fireEvent.click(screen.getByTestId('org-dsm-role-admin-use-existing'));
    expect(
      await screen.findByTestId('org-dsm-adopt-role-300000000000000008'),
    ).toBeDisabled();
    expect(
      screen.getByTestId('org-dsm-adopt-above-300000000000000008'),
    ).toHaveTextContent('drag');
    expect(
      screen.getByTestId('org-dsm-adopt-above-300000000000000008'),
    ).toHaveTextContent('above Moderators');
  });

  it('disables toggles for bits the bot lacks with the guild reason and upgrade link', async () => {
    const lacking = ALL_BITS.filter((b) => b !== 'MANAGE_CHANNELS');
    vi.mocked(permissionsApi.getOrgManagementChecks).mockResolvedValue(
      PermissionChecksResponseSchema.parse({
        guild_id: GUILD,
        checks: [
          checkResult('server-manage-roles', { base_granted: lacking }),
          checkResult(`category-${CATEGORY}`, { base_granted: lacking }),
        ],
      }),
    );
    await renderSection();
    await waitFor(() =>
      expect(switchOf('org-dsm-perm-staff-MANAGE_CHANNELS')).toBeDisabled(),
    );
    expect(switchOf('org-dsm-perm-admin-MANAGE_CHANNELS')).toBeEnabled();
    const note = screen.getByTestId('org-dsm-perm-note-MANAGE_CHANNELS');
    expect(note).toHaveTextContent('The bot does not have Manage channels.');
    fireEvent.click(screen.getByTestId('org-dsm-perm-upgrade-MANAGE_CHANNELS'));
    await waitFor(() =>
      expect(connectApi.getDiscordInstallLink).toHaveBeenCalledWith(
        ORG,
        'server_management',
      ),
    );
  });

  it('names the category when the bot role is denied a bit there', async () => {
    vi.mocked(permissionsApi.getOrgManagementChecks).mockResolvedValue(
      checksResponse({}, { granted: ALL_BITS.filter((b) => b !== 'SPEAK') }),
    );
    await renderSection(
      configured({
        staff_role: {
          id: STAFF_ROLE,
          name: 'DF Staff',
          origin: 'adopted',
          missing: false,
          permissions: ['VIEW_CHANNEL'],
        },
      }),
    );
    await waitFor(() =>
      expect(switchOf('org-dsm-perm-staff-SPEAK')).toBeDisabled(),
    );
    expect(screen.getByTestId('org-dsm-perm-note-SPEAK')).toHaveTextContent(
      "The bot's role is denied Speak in Tournament Category: remove that override in Discord.",
    );
  });

  it('renders the hierarchy warning from the blocker', async () => {
    vi.mocked(permissionsApi.getOrgManagementChecks).mockResolvedValue(
      checksResponse({
        status: 'missing_permissions',
        blockers: [
          {
            code: 'role_above_bot',
            detail: null,
            role_id: STAFF_ROLE,
            missing: [],
            role_name: 'DF Staff',
            bot_role_name: 'Bots',
            channels: [],
          },
        ],
      }),
    );
    await renderSection();
    expect(
      await screen.findByTestId('org-dsm-hierarchy-warning'),
    ).toHaveTextContent('Drag Bots above DF Staff');
  });

  it('the upgrade button calls the install link with tier=server_management', async () => {
    await renderSection(
      configured({
        setup: {
          verified_guild: OK,
          server_bits: {
            status: 'missing',
            reason: 'missing: MANAGE_ROLES, MOVE_MEMBERS',
          },
          admin_role: OK,
          staff_role: OK,
          category: OK,
        },
      }),
    );
    expect(screen.getByTestId('org-dsm-setup-server_bits')).toHaveTextContent(
      'missing Manage Roles / Permissions, Move Members',
    );
    fireEvent.click(screen.getByTestId('org-dsm-upgrade'));
    await waitFor(() =>
      expect(connectApi.getDiscordInstallLink).toHaveBeenCalledWith(
        ORG,
        'server_management',
      ),
    );
  });

  it('stale config shows banner and Reset for admins', async () => {
    vi.mocked(api.resetServerManagement).mockResolvedValue(config());
    await renderSection(configured({ stale: true }));
    expect(screen.getByTestId('org-dsm-stale')).toHaveTextContent(
      'different Discord server',
    );
    fireEvent.click(screen.getByTestId('org-dsm-reset'));
    fireEvent.click(await screen.findByTestId('org-dsm-reset-confirm'));
    await waitFor(() =>
      expect(api.resetServerManagement).toHaveBeenCalledWith(ORG),
    );
  });

  it('revoking shows "Removing roles… (n left)"', async () => {
    await renderSection(
      configured({
        state: 'revoking',
        sync: {
          state: 'partial',
          generation: 3,
          requested_at: null,
          started_at: null,
          finished_at: '2026-11-29T12:00:00Z',
          summary: { holders_remaining: { admin: 2, staff: 1 } },
        },
      }),
    );
    expect(screen.getByTestId('org-dsm-revoking')).toHaveTextContent(
      'Removing roles… (3 left)',
    );
  });

  it('role rename failure keeps old name and shows error', async () => {
    vi.mocked(api.updateServerManagement).mockRejectedValue(
      apiError(409, { code: 'role_above_bot' }),
    );
    await renderSection();
    const input = screen.getByTestId('org-dsm-role-admin-name');
    fireEvent.change(input, { target: { value: 'Event Admins' } });
    await waitFor(() => expect(section.unit?.isDirty).toBe(true));
    await act(async () => {
      expect(await section.unit!.save()).toBe(false);
    });
    expect(api.updateServerManagement).toHaveBeenCalledWith(ORG, {
      admin_role_name: 'Event Admins',
    });
    expect(screen.getByTestId('org-dsm-role-admin-name')).toHaveValue(
      'DF Admin',
    );
    expect(
      screen.getByTestId('org-dsm-role-admin-rename-error'),
    ).toHaveTextContent("above the bot's top role");
    expect(toast.error).toHaveBeenCalled();
  });

  it('missing role shows deleted-in-Discord with Create/Use existing', async () => {
    await renderSection(
      configured({
        admin_role: {
          id: ADMIN_ROLE,
          name: 'DF Admin',
          origin: 'created',
          missing: true,
          permissions: ADMIN_DEFAULTS,
        },
      }),
    );
    expect(screen.getByTestId('org-dsm-role-admin-status')).toHaveTextContent(
      'Deleted in Discord',
    );
    expect(screen.getByTestId('org-dsm-role-admin-create')).toBeInTheDocument();
    expect(
      screen.getByTestId('org-dsm-role-admin-use-existing'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('org-dsm-role-staff-create')).toBeNull();
  });

  it('creating a role confirms first and sends a create request', async () => {
    vi.mocked(api.setDfRole).mockResolvedValue(configured());
    await renderSection(
      configured({
        admin_role: {
          id: null,
          name: 'DF Admin',
          origin: null,
          missing: false,
          permissions: ADMIN_DEFAULTS,
        },
      }),
    );
    fireEvent.click(screen.getByTestId('org-dsm-role-admin-create'));
    fireEvent.click(
      await screen.findByTestId('org-dsm-role-admin-create-confirm'),
    );
    await waitFor(() =>
      expect(api.setDfRole).toHaveBeenCalledWith(ORG, {
        which: 'admin',
        mode: 'create',
        role_id: null,
        clear_permissions: false,
        confirm: false,
      }),
    );
  });

  it('bits_not_authorized shows "Not applied in <category>"', async () => {
    await renderSection(
      configured({
        categories: [category({ bits_not_authorized: ['MOVE_MEMBERS'] })],
      }),
    );
    expect(
      screen.getByTestId('org-dsm-perm-note-MOVE_MEMBERS'),
    ).toHaveTextContent(
      'Not applied in Tournament Category: someone with this permission there in Discord must save it.',
    );
  });

  it('mute/deafen hint present', async () => {
    await renderSection();
    expect(screen.getByTestId('org-dsm-mute-hint')).toHaveTextContent(
      'A server mute follows the member out of the category until someone unmutes them in Discord.',
    );
  });

  it('shows only the eight default flags until More is opened', async () => {
    await renderSection();
    expect(screen.queryByTestId('org-dsm-perm-admin-SEND_MESSAGES')).toBeNull();
    fireEvent.click(screen.getByTestId('org-dsm-perm-more'));
    expect(
      screen.getByTestId('org-dsm-perm-admin-SEND_MESSAGES'),
    ).toBeInTheDocument();
  });

  it('Sync now queues a sync and the status line reports counts', async () => {
    vi.mocked(api.syncServerManagement).mockResolvedValue({
      sync_state: 'queued',
    });
    await renderSection(
      configured({
        sync: {
          state: 'ok',
          generation: 2,
          requested_at: null,
          started_at: null,
          finished_at: new Date().toISOString(),
          summary: {
            added: 6,
            removed: 1,
            skipped_unlinked: 1,
            skipped_not_in_guild: 1,
          },
        },
      }),
    );
    expect(screen.getByTestId('org-dsm-sync-status')).toHaveTextContent(
      '6 added · 1 removed · 2 skipped',
    );
    fireEvent.click(screen.getByTestId('org-dsm-sync-now'));
    await waitFor(() =>
      expect(api.syncServerManagement).toHaveBeenCalledWith(ORG),
    );
  });

  it('shows the authority copy when Discord refuses an adopt', async () => {
    vi.mocked(events.getDiscordRoles).mockResolvedValue([
      {
        id: '300000000000000007',
        name: 'Helpers',
        color: 0,
        mentionable: false,
        position: 2,
        permissions: '0',
        above_bot: false,
      },
    ]);
    vi.mocked(api.setDfRole).mockRejectedValue(
      apiError(403, { code: 'discord_authority_required' }),
    );
    await renderSection(
      configured({
        staff_role: {
          id: null,
          name: 'DF Staff',
          origin: null,
          missing: false,
          permissions: STAFF_DEFAULTS,
        },
      }),
    );
    fireEvent.click(screen.getByTestId('org-dsm-role-staff-use-existing'));
    fireEvent.click(
      await screen.findByTestId('org-dsm-adopt-role-300000000000000007'),
    );
    expect(
      await screen.findByTestId('org-dsm-adopt-error-staff'),
    ).toHaveTextContent('Only someone who can manage this in Discord');
    expect(screen.queryByTestId('org-dsm-adopt-dialog')).toBeNull();
  });

  it('creates a category with its name after confirmation', async () => {
    vi.mocked(api.addCategory).mockResolvedValue(configured());
    await renderSection();
    fireEvent.click(screen.getByTestId('org-dsm-category-create'));
    const input = await screen.findByTestId('org-dsm-category-create-name');
    expect(
      screen.getByTestId('org-dsm-category-create-confirm'),
    ).toBeDisabled();
    fireEvent.change(input, { target: { value: 'Team Voice' } });
    fireEvent.click(screen.getByTestId('org-dsm-category-create-confirm'));
    await waitFor(() =>
      expect(api.addCategory).toHaveBeenCalledWith(ORG, {
        mode: 'create',
        name: 'Team Voice',
        channel_id: null,
        confirm: false,
      }),
    );
  });

  it('unmanaging an adopted category does not ask to delete it', async () => {
    vi.mocked(api.removeCategory).mockResolvedValue(configured());
    await renderSection();
    fireEvent.click(screen.getByTestId('org-dsm-category-remove-11'));
    await screen.findByTestId('org-dsm-category-remove-confirm-11');
    expect(
      screen.queryByTestId('org-dsm-category-delete-channel-11'),
    ).toBeNull();
    expect(api.removeCategory).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('org-dsm-category-remove-confirm-11'));
    await waitFor(() =>
      expect(api.removeCategory).toHaveBeenCalledWith(ORG, 11, false),
    );
  });

  it('lists excluded channels with an Include action', async () => {
    vi.mocked(api.includeChannel).mockResolvedValue(configured());
    await renderSection(
      configured({
        categories: [
          category({
            excluded_channels: [
              { id: '200000000000000019', name: 'Private Voice' },
            ],
          }),
        ],
      }),
    );
    expect(screen.getByText('Private Voice')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('org-dsm-include-200000000000000019'));
    expect(api.includeChannel).not.toHaveBeenCalled();
    expect(
      await screen.findByTestId('org-dsm-include-dialog'),
    ).toHaveTextContent('Private Voice');
    fireEvent.click(screen.getByTestId('org-dsm-include-confirm'));
    await waitFor(() =>
      expect(api.includeChannel).toHaveBeenCalledWith(ORG, 11, {
        channel_id: '200000000000000019',
      }),
    );
  });

  it('an invalid role name selects the section', async () => {
    await renderSection();
    fireEvent.change(screen.getByTestId('org-dsm-role-staff-name'), {
      target: { value: '   ' },
    });
    await act(async () => {
      expect(await section.unit!.save()).toBe(false);
    });
    expect(selectSection).toHaveBeenCalledWith('discord-server-management');
    expect(api.updateServerManagement).not.toHaveBeenCalled();
  });
});
