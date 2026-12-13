// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react';
import { useMemo, type ReactNode, type RefObject } from 'react';
import { toast } from 'sonner';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { updateOrganization } from '~/components/api/api';
import type { OrganizationType } from '~/components/organization/schemas';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { status } from '~/features/discord-membership-sync/__tests__/fixtures';
import { getMembershipSync } from '~/features/discord-membership-sync/api';
import { promotionKeys } from '~/features/org-features/queryKeys';
import { useUserStore } from '~/store/userStore';
import { useOrgProfileSections } from '../useOrgProfileSections';

vi.mock('~/features/discord-membership-sync/api', () => ({
  getMembershipSync: vi.fn(),
  patchMembershipSync: vi.fn(),
  reconcileMembershipSync: vi.fn(),
}));
vi.mock('~/features/discord-connect/api', () => ({
  getDiscordBotStatus: vi.fn().mockResolvedValue({
    has_bot: false,
    reason: 'no_server_configured',
    guild_name: null,
  }),
  getDiscordInstallLink: vi.fn(),
}));

function DiscordHarness() {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const org = useMemo(
    () => ({
      ...ORG,
      owner_id: 11,
      discord_server_id: status.guild_id,
      admin_ids: [14],
      staff_ids: [13],
      members_viewer_pk: viewerPk,
    }),
    [viewerPk],
  );
  const { sections } = useOrgProfileSections(org, sectionsRef);
  return <>{sections.find((s) => s.value === 'discord')?.content}</>;
}

it.each([
  { viewer: { pk: 11 }, visible: true, role: 'owner' },
  { viewer: { pk: 14 }, visible: true, role: 'org admin' },
  { viewer: { pk: 12, is_staff: true }, visible: true, role: 'site admin' },
  {
    viewer: { pk: 12, org_admin_ids: [7] },
    visible: false,
    role: 'untrusted user snapshot',
  },
  { viewer: { pk: 13 }, visible: false, role: 'staff' },
])(
  'membership panel visible=$visible for $role',
  async ({ viewer, visible }) => {
    useUserStore.setState({ currentUser: viewer as never });
    vi.mocked(getMembershipSync).mockReset().mockResolvedValue(status);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DiscordHarness />
      </QueryClientProvider>,
    );
    expect(screen.queryByTestId('membership-sync-panel') !== null).toBe(
      visible,
    );
    expect(screen.getByTestId('org-discord-connection')).toBeInTheDocument();
    if (!visible) expect(getMembershipSync).not.toHaveBeenCalled();
  },
);

it('only unsaved guild changes block the independent sync control', async () => {
  useUserStore.setState({ currentUser: { pk: 11 } as never });
  vi.mocked(getMembershipSync).mockResolvedValue(status);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DiscordHarness />
    </QueryClientProvider>,
  );
  const toggle = screen.getByTestId('membership-sync-toggle');
  await waitFor(() => expect(toggle).not.toBeDisabled());
  fireEvent.change(screen.getByTestId('org-discord-input'), {
    target: { value: 'https://discord.gg/new-invite' },
  });
  expect(toggle).not.toBeDisabled();
  fireEvent.change(screen.getByTestId('org-discord-server-id-input'), {
    target: { value: '987654321098765432' },
  });
  expect(toggle).toBeDisabled();
  expect(screen.getByText('Save the linked server first.')).toBeInTheDocument();
  fireEvent.change(screen.getByTestId('org-discord-server-id-input'), {
    target: { value: status.guild_id },
  });
  expect(toggle).not.toBeDisabled();
});

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  updateOrganization: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

const ORG = {
  pk: 7,
  name: 'Org',
  description: '',
  logo: '',
  timezone: 'America/New_York',
} as OrganizationType;

const selectSection = vi.fn();
const sectionOfField = vi.fn(
  (_field: string, _within?: readonly string[]) => 'general',
);
const sectionsRef = {
  current: {
    selectSection,
    sectionOfField,
  },
} as unknown as RefObject<SettingsDialogHandle<string> | null>;

let unit: SettingsFormUnit;

function Harness(): ReactNode {
  const { sections, unit: u } = useOrgProfileSections(ORG, sectionsRef);
  unit = u;
  return <div>{sections.find((s) => s.value === 'general')?.content}</div>;
}

function renderHarness(qc = new QueryClient()) {
  return render(
    <QueryClientProvider client={qc}>
      <Harness />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.mocked(updateOrganization).mockReset();
  selectSection.mockReset();
});

describe('useOrgProfileSections unit', () => {
  it('unit.isDirty flips after editing name', () => {
    renderHarness();
    expect(unit.isDirty).toBe(false);
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'New' },
    });
    expect(unit.isDirty).toBe(true);
  });

  it('unit.save PATCHes via updateOrganization and resolves true', async () => {
    vi.mocked(updateOrganization).mockResolvedValue(ORG);
    renderHarness();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'New' },
    });
    let ok = false;
    await act(async () => {
      ok = await unit.save();
    });
    expect(ok).toBe(true);
    expect(updateOrganization).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ name: 'New' }),
    );
    expect(unit.isDirty).toBe(false);
  });

  it('unit.save refreshes this org’s rendered promo DMs for every viewer', async () => {
    vi.mocked(updateOrganization).mockResolvedValue(ORG);
    const qc = new QueryClient();
    const renderKey = (orgId: number, viewerPk: number) => [
      ...promotionKeys.all(orgId, viewerPk),
      'render',
      1,
      2,
      3,
    ];
    const keys = [renderKey(7, 11), renderKey(7, 12), renderKey(8, 11)];
    for (const key of keys) qc.setQueryData(key, { text: 'old' });
    renderHarness(qc);
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'New' },
    });
    await act(async () => {
      await unit.save();
    });
    const invalid = keys.map(
      (key) => qc.getQueryState(key)?.isInvalidated ?? false,
    );
    expect(invalid).toEqual([true, true, false]);
  });

  it('unit.save resolves false, stays dirty and toasts when the request fails', async () => {
    vi.mocked(updateOrganization).mockRejectedValue(new Error('boom'));
    renderHarness();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'New' },
    });
    let ok = true;
    await act(async () => {
      ok = await unit.save();
    });
    expect(ok).toBe(false);
    expect(unit.isDirty).toBe(true);
    expect(toast.error).toHaveBeenCalledWith('boom');
  });

  it('unit.save resolves false and selects the section on an invalid logo URL', async () => {
    renderHarness();
    fireEvent.change(screen.getByTestId('org-logo-input'), {
      target: { value: 'not a url' },
    });
    let ok = true;
    await act(async () => {
      ok = await unit.save();
    });
    expect(ok).toBe(false);
    expect(updateOrganization).not.toHaveBeenCalled();
    expect(selectSection).toHaveBeenCalledWith('general');
  });

  it('looks fields up within the profile sections only', async () => {
    renderHarness();
    fireEvent.change(screen.getByTestId('org-logo-input'), {
      target: { value: 'not a url' },
    });
    await act(async () => {
      await unit.save();
    });
    expect(sectionOfField).toHaveBeenCalledWith('logo', [
      'general',
      'discord',
      'members',
      'rules',
    ]);
  });

  it('does not select the section when select is false', async () => {
    renderHarness();
    fireEvent.change(screen.getByTestId('org-logo-input'), {
      target: { value: 'not a url' },
    });
    await act(async () => {
      await unit.save({ select: false });
    });
    expect(selectSection).not.toHaveBeenCalled();
  });

  it('discard restores organization values', () => {
    renderHarness();
    fireEvent.change(screen.getByTestId('org-name-input'), {
      target: { value: 'New' },
    });
    act(() => unit.discard());
    expect(unit.isDirty).toBe(false);
    expect(screen.getByTestId('org-name-input')).toHaveValue('Org');
  });

  it('puts Discord in its own group and the rest under Organization', () => {
    const { result } = renderHook(
      () => useOrgProfileSections(ORG, sectionsRef),
      {
        wrapper: ({ children }) => (
          <QueryClientProvider client={new QueryClient()}>
            {children}
          </QueryClientProvider>
        ),
      },
    );
    expect(
      result.current.sections.map(({ value, group }) => [value, group]),
    ).toEqual([
      ['general', 'Organization'],
      ['discord', 'Discord'],
      ['members', 'Organization'],
      ['rules', 'Organization'],
    ]);
  });

  it('returns no sections when not visible', () => {
    const { result } = renderHook(
      () => useOrgProfileSections(ORG, sectionsRef, false),
      {
        wrapper: ({ children }) => (
          <QueryClientProvider client={new QueryClient()}>
            {children}
          </QueryClientProvider>
        ),
      },
    );
    expect(result.current.sections).toEqual([]);
  });
});
