// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { getOrgManagementChecks } from '~/features/discord-permissions/api';
import {
  PermissionChecksResponseSchema,
  type PermissionChecksResponse,
} from '~/features/discord-permissions/schemas';
import { config } from '~/features/discord-server-management/__tests__/fixtures';
import { getServerManagement } from '~/features/discord-server-management/api';
import { useUserStore } from '~/store/userStore';
import { getDiscordBotStatus, getDiscordInstallLink } from '../api';
import { DiscordConnectionCard } from '../DiscordConnectionCard';

vi.mock('../api', () => ({
  getDiscordBotStatus: vi.fn(),
  getDiscordInstallLink: vi.fn(),
}));
vi.mock('~/features/discord-server-management/api', async (importOriginal) => ({
  ...(await importOriginal<
    typeof import('~/features/discord-server-management/api')
  >()),
  getServerManagement: vi.fn(),
}));
vi.mock('~/features/discord-permissions/api', () => ({
  getOrgManagementChecks: vi.fn(),
  postOrgManagementChecks: vi.fn(),
  postOrgPermissionChecks: vi.fn(),
  getEventPermissionChecks: vi.fn(),
  postEventPermissionChecks: vi.fn(),
}));

function guildChecks(missing: string[]): PermissionChecksResponse {
  const check = (key: string, flags: string[]) => ({
    key,
    action: key.replaceAll('-', '_'),
    status: flags.length ? 'missing_permissions' : 'verified',
    destination: {
      kind: 'guild',
      channel_id: null,
      parent_id: null,
      name: null,
      channel_type: null,
      source: 'guild',
    },
    required_all: ['MANAGE_ROLES'],
    required_any: [],
    missing: flags,
    granted: null,
    effective_permissions: null,
    raw_permissions: null,
    base_granted: null,
    bypass: null,
    blockers: [],
    reason: null,
    checked_at: '2026-11-29T12:00:00Z',
    expires_at: '2099-01-01T00:00:00Z',
    retry_after_seconds: null,
    refresh_state: 'cached',
  });
  return PermissionChecksResponseSchema.parse({
    guild_id: '123456789012345678',
    checks: [
      check('server-manage-roles', missing),
      check('server-manage-channels', []),
      check('server-move-members', []),
    ],
  });
}

const assign = vi.fn();
Object.defineProperty(window, 'location', {
  value: { ...window.location, assign },
  writable: true,
});

function renderCard(
  props: Partial<Parameters<typeof DiscordConnectionCard>[0]> = {},
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DiscordConnectionCard
        orgId={4}
        serverId={null}
        hasUnsavedChanges={false}
        {...props}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useUserStore.setState({
    currentUser: { pk: 5, username: 'viewer' } as UserType,
  });
});

afterEach(() => {
  vi.mocked(getOrgManagementChecks).mockReset();
  vi.mocked(getDiscordBotStatus).mockReset();
  vi.mocked(getDiscordInstallLink).mockReset();
  assign.mockReset();
});

describe('DiscordConnectionCard', () => {
  it('connects an org with no server by sending the browser to Discord', async () => {
    vi.mocked(getDiscordBotStatus).mockResolvedValue({
      has_bot: false,
      reason: 'no_server_configured',
      guild_name: null,
    });
    vi.mocked(getDiscordInstallLink).mockResolvedValue({
      url: 'https://discord.com/oauth2/authorize?x=1',
    });
    renderCard();

    expect(await screen.findByTestId('org-discord-not-connected')).toBeTruthy();
    fireEvent.click(
      screen.getByRole('button', { name: /connect discord server/i }),
    );

    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith(
        'https://discord.com/oauth2/authorize?x=1',
      ),
    );
    expect(getDiscordInstallLink).toHaveBeenCalledWith(4, 'base');
  });

  it('shows the connected server name and offers to switch', async () => {
    vi.mocked(getDiscordBotStatus).mockResolvedValue({
      has_bot: true,
      reason: null,
      guild_name: 'Tournament Server',
    });
    renderCard({ serverId: '123456789012345678' });

    expect(
      (await screen.findByTestId('org-discord-connected')).textContent,
    ).toContain('Tournament Server');
    expect(screen.getByText('Bot connected')).toBeTruthy();
    expect(screen.getByRole('button', { name: /switch server/i })).toBeTruthy();
  });

  it('flags a configured server the bot is missing from', async () => {
    vi.mocked(getDiscordBotStatus).mockResolvedValue({
      has_bot: false,
      reason: null,
      guild_name: null,
    });
    renderCard({ serverId: '123456789012345678' });

    expect(await screen.findByTestId('org-discord-bot-missing')).toBeTruthy();
    expect(
      screen.getByRole('button', { name: /add bot to server/i }),
    ).toBeTruthy();
  });

  it('blocks leaving for Discord while settings are unsaved', async () => {
    vi.mocked(getDiscordBotStatus).mockResolvedValue({
      has_bot: false,
      reason: 'no_server_configured',
      guild_name: null,
    });
    renderCard({ hasUnsavedChanges: true });

    const button = await screen.findByTestId('org-discord-connect-button');
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(
      screen.getByText(/save or discard your changes first/i),
    ).toBeTruthy();
  });

  describe('Grant server management', () => {
    beforeEach(() => {
      vi.mocked(getDiscordBotStatus).mockResolvedValue({
        has_bot: true,
        reason: null,
        guild_name: 'Tournament Server',
      });
      vi.mocked(getDiscordInstallLink).mockResolvedValue({
        url: 'https://discord.com/oauth2/authorize?tier=2',
      });
      vi.mocked(getServerManagement).mockResolvedValue(config());
    });

    it('does not offer a roster-only upgrade to a viewer the server marks read-only', async () => {
      vi.mocked(getServerManagement).mockResolvedValue(
        config({ viewer: { can_manage: false } }),
      );
      vi.mocked(getOrgManagementChecks).mockResolvedValue(
        guildChecks(['MANAGE_ROLES']),
      );
      renderCard({
        serverId: '123456789012345678',
        managementState: 'enabled',
      });
      await screen.findByTestId('org-discord-connected');
      await waitFor(() => expect(getServerManagement).toHaveBeenCalledWith(4));
      await waitFor(() => expect(getOrgManagementChecks).toHaveBeenCalled());
      await new Promise((r) => setTimeout(r, 20));
      expect(screen.queryByTestId('org-discord-upgrade-button')).toBeNull();
    });

    it('offers the upgrade when management is enabled and guild checks miss bits', async () => {
      vi.mocked(getOrgManagementChecks).mockResolvedValue(
        guildChecks(['MANAGE_ROLES']),
      );
      renderCard({
        serverId: '123456789012345678',
        managementState: 'enabled',
      });

      fireEvent.click(await screen.findByTestId('org-discord-upgrade-button'));
      await waitFor(() =>
        expect(getDiscordInstallLink).toHaveBeenCalledWith(
          4,
          'server_management',
        ),
      );
      await waitFor(() =>
        expect(assign).toHaveBeenCalledWith(
          'https://discord.com/oauth2/authorize?tier=2',
        ),
      );
      expect(getOrgManagementChecks).toHaveBeenCalledWith(
        4,
        false,
        expect.anything(),
      );
    });

    it('hides the upgrade when the guild checks pass', async () => {
      vi.mocked(getOrgManagementChecks).mockResolvedValue(guildChecks([]));
      renderCard({
        serverId: '123456789012345678',
        managementState: 'enabled',
      });
      await screen.findByTestId('org-discord-connected');
      await waitFor(() => expect(getOrgManagementChecks).toHaveBeenCalled());
      await new Promise((r) => setTimeout(r, 20));
      expect(screen.queryByTestId('org-discord-upgrade-button')).toBeNull();
    });

    it('does not check or offer the upgrade while management is off', async () => {
      renderCard({
        serverId: '123456789012345678',
        managementState: 'disabled',
      });
      await screen.findByTestId('org-discord-connected');
      await new Promise((r) => setTimeout(r, 20));
      expect(getOrgManagementChecks).not.toHaveBeenCalled();
      expect(screen.queryByTestId('org-discord-upgrade-button')).toBeNull();
    });
  });
});
