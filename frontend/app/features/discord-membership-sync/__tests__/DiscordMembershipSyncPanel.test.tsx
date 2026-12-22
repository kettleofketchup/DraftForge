// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { toast } from 'sonner';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DiscordMembershipSyncPanel } from '../DiscordMembershipSyncPanel';
import {
  getMembershipSync,
  patchMembershipSync,
  reconcileMembershipSync,
} from '../api';
import { status } from './fixtures';

vi.mock('../api', () => ({
  getMembershipSync: vi.fn(),
  patchMembershipSync: vi.fn(),
  reconcileMembershipSync: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getMembershipSync).mockResolvedValue(status);
  vi.mocked(patchMembershipSync).mockResolvedValue({
    ...status,
    enabled: true,
    generation: 4,
    state: 'pending',
  });
});
function setup(
  props: Partial<Parameters<typeof DiscordMembershipSyncPanel>[0]> = {},
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <form data-testid="outer-form">
        <DiscordMembershipSyncPanel
          orgId={7}
          savedGuildId={status.guild_id}
          guildDirty={false}
          {...props}
        />
      </form>
    </QueryClientProvider>,
  );
}
async function toggle() {
  const control = await screen.findByTestId('membership-sync-toggle');
  await waitFor(() => expect(control).not.toBeDisabled());
  fireEvent.click(control);
}

describe('DiscordMembershipSyncPanel', () => {
  it('opens confirmation before enabling, cancel rolls back', async () => {
    setup();
    await toggle();
    expect(screen.getByRole('alertdialog')).toHaveTextContent(
      /all human members/i,
    );
    expect(patchMembershipSync).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('membership-sync-cancel'));
    expect(screen.getByTestId('membership-sync-toggle')).toHaveAttribute(
      'aria-checked',
      'false',
    );
    expect(patchMembershipSync).not.toHaveBeenCalled();
  });
  it('confirm persists immediately', async () => {
    setup();
    await toggle();
    fireEvent.click(screen.getByTestId('membership-sync-confirm'));
    await waitFor(() =>
      expect(patchMembershipSync).toHaveBeenCalledWith(7, {
        enabled: true,
        expected_generation: 3,
      }),
    );
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    );
  });
  it('409 shows conflict and rolls back', async () => {
    vi.mocked(patchMembershipSync).mockRejectedValue({
      response: {
        status: 409,
        data: { error: 'Configuration changed. Reload and try again.' },
      },
    });
    setup();
    await toggle();
    fireEvent.click(screen.getByTestId('membership-sync-confirm'));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Configuration changed',
    );
    expect(toast.error).toHaveBeenCalled();
    expect(screen.getByTestId('membership-sync-toggle')).toHaveAttribute(
      'aria-checked',
      'false',
    );
  });
  it('no guild disables toggle with copy', async () => {
    setup({ savedGuildId: null });
    expect(
      await screen.findByText('Connect a Discord server first.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('membership-sync-toggle')).toBeDisabled();
  });
  it('unsaved guild blocks enable and reconcile', async () => {
    setup({ guildDirty: true });
    expect(
      await screen.findByText('Save the linked server first.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('membership-sync-toggle')).toBeDisabled();
    expect(screen.getByTestId('membership-sync-reconcile')).toBeDisabled();
  });
  it.each([
    ['pending', 'Syncing members…'],
    ['syncing', 'Syncing members…'],
    ['healthy', 'Healthy'],
    [
      'degraded',
      "Sync paused: Discord member access is unavailable. No members are being removed. We'll retry.",
    ],
    [
      'blocked',
      "Sync paused: Discord member access is unavailable. No members are being removed. We'll retry.",
    ],
  ] as const)('%s status has accessible health copy', async (state, copy) => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state,
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        copy,
      ),
    );
    expect(screen.getByTestId('membership-sync-status')).toHaveAttribute(
      'aria-live',
      'polite',
    );
  });
  it('hides the repair summary until a repair has run', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'pending',
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        'Syncing members…',
      ),
    );
    expect(
      screen.queryByTestId('membership-sync-summary'),
    ).not.toBeInTheDocument();
  });
  it('hides the repair summary while sync is off', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      last_attempt_at: '2026-01-01T00:00:00Z',
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        'Live membership sync is off.',
      ),
    );
    expect(
      screen.queryByTestId('membership-sync-summary'),
    ).not.toBeInTheDocument();
  });
  it('queued repair says so and blocks another reconcile', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'queued',
      last_attempt_at: '2026-01-01T00:00:00Z',
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        'Repair queued',
      ),
    );
    expect(screen.getByTestId('membership-sync-reconcile')).toBeDisabled();
    expect(screen.getByTestId('membership-sync-summary')).toHaveTextContent(
      /^Last repair:/,
    );
  });
  it('partial summary says incomplete', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'degraded',
      reason: 'repair_incomplete',
      last_attempt_at: '2026-01-01T00:00:00Z',
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-summary')).toHaveTextContent(
        /incomplete/i,
      ),
    );
    expect(screen.queryByText(/^Healthy/)).not.toBeInTheDocument();
  });
  it.each(['healthy', 'degraded'] as const)(
    '%s allows manual reconciliation before automatic repair is due',
    async (state) => {
      vi.mocked(getMembershipSync).mockResolvedValue({
        ...status,
        enabled: true,
        state,
        next_reconcile_at: '2099-01-01T00:00:00Z',
      });
      setup();
      await waitFor(() =>
        expect(
          screen.getByTestId('membership-sync-reconcile'),
        ).not.toBeDisabled(),
      );
      expect(screen.queryByText(/Available after/)).not.toBeInTheDocument();
    },
  );
  it('reconcile disabled during manual cooldown', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'healthy',
      manual_reconcile_available_at: '2099-01-01T00:00:00Z',
    });
    setup();
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        'Healthy',
      ),
    );
    expect(screen.getByTestId('membership-sync-reconcile')).toBeDisabled();
  });
  it('manual cooldown expires without waiting for automatic repair', async () => {
    vi.useFakeTimers();
    const now = Date.now();
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'healthy',
      next_reconcile_at: new Date(now + 900_000).toISOString(),
      manual_reconcile_available_at: new Date(now + 60_000).toISOString(),
    });
    try {
      setup();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      const button = screen.getByTestId('membership-sync-reconcile');
      expect(button).toBeDisabled();
      expect(screen.getByText(/Available after/)).toBeInTheDocument();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(59_998);
      });
      expect(button).toBeDisabled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      expect(button).not.toBeDisabled();
      expect(screen.queryByText(/Available after/)).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
  it('reconcile is disabled while loading and never claims completion from 202', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'healthy',
    });
    let resolve!: (value: typeof status) => void;
    vi.mocked(reconcileMembershipSync).mockImplementation(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    );
    setup();
    const button = screen.getByTestId('membership-sync-reconcile');
    await waitFor(() => expect(button).not.toBeDisabled());
    fireEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'pending',
    });
    resolve({ ...status, enabled: true, state: 'pending' });
    await waitFor(() =>
      expect(screen.getByTestId('membership-sync-status')).toHaveTextContent(
        'Syncing members…',
      ),
    );
    expect(
      screen.queryByText(/completed successfully/i),
    ).not.toBeInTheDocument();
  });
  it('disable confirmation explains no undo and stays available with dirty guild', async () => {
    vi.mocked(getMembershipSync).mockResolvedValue({
      ...status,
      enabled: true,
      state: 'blocked',
    });
    setup({ guildDirty: true });
    await toggle();
    expect(screen.getByRole('alertdialog')).toHaveTextContent(/not undone/i);
    expect(screen.getByRole('alertdialog')).toHaveTextContent(
      /manual member management resumes/i,
    );
    fireEvent.click(screen.getByTestId('membership-sync-confirm'));
    await waitFor(() =>
      expect(patchMembershipSync).toHaveBeenCalledWith(7, {
        enabled: false,
        expected_generation: 3,
      }),
    );
  });
  it('Escape dismissal does not save', async () => {
    setup();
    await toggle();
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' });
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    );
    expect(patchMembershipSync).not.toHaveBeenCalled();
  });
  it('buttons are type=button and no nested form is introduced', async () => {
    setup();
    await toggle();
    for (const button of screen.getAllByRole('button', { hidden: true }))
      expect(button).toHaveAttribute('type', 'button');
    expect(document.querySelectorAll('form')).toHaveLength(1);
  });
});
