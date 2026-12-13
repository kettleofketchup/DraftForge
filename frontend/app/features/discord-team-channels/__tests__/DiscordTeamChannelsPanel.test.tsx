// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { SERVER_MANAGEMENT_SECTION_ID } from '~/features/discord-server-management/access';
import { useUserCacheStore } from '~/store/userCacheStore';
import {
  DiscordTeamChannelsPanel,
  SERVER_MANAGEMENT_SETTINGS,
} from '../DiscordTeamChannelsPanel';
import { teamChannelKeys } from '../queryKeys';
import type { JobStatus, TeamChannelsResponse } from '../schemas';
import { job } from './fixtures';

const mocks = vi.hoisted(() => ({
  access: vi.fn(),
  channels: vi.fn(),
  action: vi.fn(),
  job: vi.fn(),
  mutate: vi.fn(),
  toastError: vi.fn(),
}));
vi.mock('../queries', () => ({
  useChannelAccess: mocks.access,
  useTeamChannels: mocks.channels,
  useTeamChannelAction: mocks.action,
  useDiscordJob: mocks.job,
}));
vi.mock('sonner', () => ({
  toast: { error: mocks.toastError, info: vi.fn() },
}));

const category = {
  id: 1,
  channel_id: '100000000000000001',
  name: 'Tournament rooms',
  lobby_channel_id: null,
};
let data: TeamChannelsResponse;
let currentJob: JobStatus | undefined;
let client: QueryClient;
function tree(orgId: number | null = 4, hideSettingsLink?: boolean) {
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <DiscordTeamChannelsPanel
            scope={{ kind: 'tournament', id: 7 }}
            orgId={orgId}
            hideSettingsLink={hideSettingsLink}
          />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>
  );
}
function mount(orgId: number | null = 4, hideSettingsLink?: boolean) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(tree(orgId, hideSettingsLink));
}
function apiError(code: string, status = 409) {
  const body = {
    detail: code,
    code,
    discord_code: null,
    retry_after: null,
    missing: null,
    channels: null,
    confirm: null,
    errors: null,
  };
  return new AxiosError('fail', 'ERR', undefined, undefined, {
    status,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
    data: body,
  });
}
afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  currentJob = undefined;
  useUserCacheStore.getState().reset();
  useUserCacheStore
    .getState()
    .upsert({ pk: 11, username: 'player_eleven', nickname: 'Eleven' } as never);
  data = {
    scope_kind: 'tournament',
    scope_id: 7,
    enabled: true,
    can_manage: true,
    in_progress: false,
    category_id: category.channel_id,
    lobby: null,
    categories: [category],
    teams: [
      {
        team_pk: 9,
        event_team_pk: null,
        name: 'Team One',
        size: 5,
        record_id: null,
        members: [
          { user_pk: 11, linked: true },
          { user_pk: 12, linked: false },
        ],
      },
    ],
    records: [],
    job: null,
  };
  mocks.access.mockReturnValue({ allowed: true });
  mocks.channels.mockImplementation(() => ({ data }));
  mocks.job.mockImplementation(() => ({ data: currentJob }));
  mocks.action.mockReturnValue({ mutateAsync: mocks.mutate, isPending: false });
  mocks.mutate.mockResolvedValue({ job_id: 'new-job' });
});

describe('DiscordTeamChannelsPanel', () => {
  it('lists team sizes, linked counts and creates with the selected category and lobby option', async () => {
    mount();
    expect(screen.getByText('Team One')).toBeInTheDocument();
    expect(
      screen.getByTestId('discord-team-channels-team-9'),
    ).toHaveTextContent('5 slots');
    expect(
      screen.getByTestId('discord-team-channels-team-9'),
    ).toHaveTextContent('1 of 2 linked');
    fireEvent.click(screen.getByTestId('discord-team-channels-lobby-checkbox'));
    fireEvent.click(screen.getByTestId('discord-team-channels-create'));
    await waitFor(() =>
      expect(mocks.mutate).toHaveBeenCalledWith({
        action: 'create',
        body: { category_id: category.channel_id, create_lobby: true },
      }),
    );
    await waitFor(() => expect(mocks.job).toHaveBeenCalledWith('new-job'));
  });
  it('renders nothing and never enables the channel query without server access', () => {
    mocks.access.mockReturnValue({ allowed: false });
    const { container } = mount();
    expect(container).toBeEmptyDOMElement();
    expect(mocks.channels).toHaveBeenCalledWith(
      { kind: 'tournament', id: 7 },
      false,
    );
  });
  it('does not expose controls when the server says management is not allowed', () => {
    data.can_manage = false;
    mount();
    expect(
      screen.queryByTestId('discord-team-channels-create'),
    ).not.toBeInTheDocument();
  });
  it('surfaces a load failure with its server reason', () => {
    mocks.channels.mockImplementation(() => ({
      data: undefined,
      error: apiError('management_disabled'),
    }));
    mount();
    expect(screen.getByTestId('discord-team-channels-error')).toHaveTextContent(
      'Server management is off',
    );
  });
  it.each(['queued', 'running'] as const)(
    'disables every action and shows progress during a %s job',
    (state) => {
      data.job = { ...job(state), progress: 1, total: 2 };
      mount();
      for (const action of ['create', 'move-teams', 'move-lobby', 'remove'])
        expect(
          screen.getByTestId(`discord-team-channels-${action}`),
        ).toBeDisabled();
      expect(
        screen.getByTestId('discord-team-channels-progress'),
      ).toHaveTextContent('1 of 2');
    },
  );
  it('disables return with lobby guidance when no lobby is configured', () => {
    mount();
    expect(
      screen.getByTestId('discord-team-channels-move-lobby'),
    ).toBeDisabled();
    expect(
      screen.getByTestId('discord-team-channels-no-lobby'),
    ).toHaveTextContent('org admin');
    expect(
      screen.getByRole('link', { name: /Server management/ }),
    ).toHaveAttribute(
      'href',
      '/organizations/4?settings=discord-server-management',
    );
  });
  it('keeps the no-lobby guidance but drops its settings link when the host links there already', () => {
    mount(4, true);
    expect(
      screen.getByTestId('discord-team-channels-no-lobby'),
    ).toHaveTextContent('An org admin can pick one in Server management');
    expect(
      screen.queryByRole('link', { name: /Server management/ }),
    ).not.toBeInTheDocument();
  });
  it('gives the no-lobby settings link and category picker a 44px touch target', () => {
    mount();
    expect(screen.getByRole('link', { name: /Server management/ })).toHaveClass(
      'min-h-11',
    );
    expect(screen.getByRole('combobox', { name: 'Category' })).toHaveClass(
      'min-h-11',
    );
  });
  it('keeps every action button 44px tall above the phone breakpoint too', () => {
    mount();
    for (const name of [
      'Create team channels',
      'Move players to team channels',
      'Return to lobby',
      'Remove team channels',
    ])
      expect(screen.getByRole('button', { name })).toHaveClass(
        'min-h-11',
        'sm:min-h-11',
      );
  });
  it('keeps the remove confirmation buttons 44px tall above the phone breakpoint too', () => {
    mount();
    fireEvent.click(
      screen.getByRole('button', { name: 'Remove team channels' }),
    );
    const dialog = screen.getByRole('alertdialog');
    for (const name of ['Cancel', 'Remove'])
      expect(within(dialog).getByRole('button', { name })).toHaveClass(
        'min-h-11',
        'sm:min-h-11',
      );
  });
  it('expands the per-player report from a 44px toggle', () => {
    currentJob = {
      ...job('done'),
      kind: 'move_to_teams',
      moves: [{ user_pk: 11, outcome: 'moved', detail: null }],
    };
    mount();
    const toggle = screen.getByText('Per-player report').closest('summary')!;
    expect(toggle).toHaveClass('min-h-11');
    const details = toggle.closest('details')!;
    expect(details).not.toHaveAttribute('open');
    fireEvent.click(toggle);
    expect(details).toHaveAttribute('open');
  });
  it('hides the lobby checkbox when the selected category has a lobby', () => {
    data.categories = [{ ...category, lobby_channel_id: '100000000000000002' }];
    data.lobby = { id: '100000000000000002', name: 'Lobby' };
    mount();
    expect(
      screen.queryByTestId('discord-team-channels-lobby-checkbox'),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId('discord-team-channels-move-lobby'),
    ).toBeEnabled();
  });
  it('asks for confirmation before removing channels', async () => {
    mount();
    fireEvent.click(screen.getByTestId('discord-team-channels-remove'));
    expect(mocks.mutate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('discord-team-channels-remove-confirm'));
    await waitFor(() =>
      expect(mocks.mutate).toHaveBeenCalledWith({ action: 'remove' }),
    );
  });
  it('shows strict server rejections instead of pretending the action started', async () => {
    mocks.mutate.mockRejectedValue(apiError('job_in_progress'));
    mount();
    fireEvent.click(screen.getByTestId('discord-team-channels-move-teams'));
    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledWith(
        expect.stringContaining('already running'),
      ),
    );
    expect(mocks.job).not.toHaveBeenCalledWith('new-job');
  });
  it('renders per-member outcomes with the shared avatar and display name', () => {
    currentJob = {
      ...job('partial'),
      kind: 'move_to_teams',
      moves: [
        { user_pk: 11, outcome: 'outside_category', detail: null },
        { user_pk: 12, outcome: 'no_discord', detail: null },
        { user_pk: 13, outcome: 'moved', detail: 'unmute_failed' },
      ],
    };
    mount();
    expect(
      screen.getByTestId('discord-team-channels-report'),
    ).toHaveTextContent('Outside category 1');
    expect(
      screen.getByTestId('discord-team-channels-report'),
    ).toHaveTextContent('partly done');
    const row = screen.getByTestId('discord-team-channels-report-user-11');
    expect(row).toHaveTextContent('Eleven');
    expect(row).toHaveTextContent('Outside category');
    expect(row.querySelector('img, [data-slot="avatar"]')).not.toBeNull();
    expect(
      screen.getByTestId('discord-team-channels-report-user-13'),
    ).toHaveTextContent('could not unmute');
  });
  it('explains a failed job reason', () => {
    currentJob = { ...job('failed'), error: 'bot_missing' };
    mount();
    expect(
      screen.getByTestId('discord-team-channels-report'),
    ).toHaveTextContent('bot is not in the Discord server');
  });
  it('lists channel outcomes including occupied channels kept for later', () => {
    currentJob = {
      ...job('partial'),
      kind: 'remove',
      channels: [
        {
          outcome: 'deleted',
          record_id: 1,
          kind: 'team_voice',
          team_pk: 9,
          event_team_pk: null,
          channel_id: '1',
          name: 'Team One',
          unclaimed_same_name: null,
          unmute_failed: [],
        },
        {
          outcome: 'occupied',
          record_id: 2,
          kind: 'team_voice',
          team_pk: 10,
          event_team_pk: null,
          channel_id: '2',
          name: 'Team Two',
          unclaimed_same_name: null,
          unmute_failed: [],
        },
      ],
    };
    mount();
    const report = screen.getByTestId('discord-team-channels-report');
    expect(report).toHaveTextContent('Removed 1');
    expect(report).toHaveTextContent('Occupied, retrying later 1');
    expect(
      screen.getByTestId('discord-team-channels-report-channel-2'),
    ).toHaveTextContent('Team Two');
  });
  it('shows abandoned channel rows with manual removal guidance', () => {
    data.records = [
      {
        id: 1,
        kind: 'team_voice',
        state: 'abandoned',
        name: 'Old Team',
        channel_id: '100000000000000004',
        parent_id: category.channel_id,
        user_limit: 5,
        team_pk: null,
        event_team_pk: null,
        delete_after: null,
        delete_attempts: 12,
        last_error: 'occupied',
      },
    ];
    mount();
    expect(
      screen.getByTestId('discord-team-channels-abandoned-1'),
    ).toHaveTextContent('remove it in Discord when empty');
  });
  it('shows the earliest active cleanup deadline in local time', () => {
    data.records = ['2026-12-02T12:00:00Z', '2026-12-01T12:00:00Z'].map(
      (date, i) => ({
        id: i,
        kind: 'team_voice' as const,
        state: 'active' as const,
        name: `Room ${i}`,
        channel_id: `10000000000000000${i}`,
        parent_id: category.channel_id,
        user_limit: 5,
        team_pk: null,
        event_team_pk: null,
        delete_after: date,
        delete_attempts: 0,
        last_error: null,
      }),
    );
    mount();
    const cleanupText = screen.getByTestId('discord-team-channels-cleanup');
    expect(cleanupText).toHaveTextContent(
      new Date('2026-12-01T12:00:00Z').toLocaleString(),
    );
    expect(cleanupText).toHaveTextContent('only when empty');
  });
  it('keeps channels while the tournament is in progress', () => {
    data.in_progress = true;
    mount();
    expect(
      screen.getByTestId('discord-team-channels-cleanup'),
    ).toHaveTextContent('Kept while the tournament is in progress');
  });
  it('keeps every button disabled after accepting a job until its status arrives', async () => {
    mount();
    fireEvent.click(screen.getByTestId('discord-team-channels-create'));
    await waitFor(() => expect(mocks.job).toHaveBeenCalledWith('new-job'));
    expect(screen.getByTestId('discord-team-channels-create')).toBeDisabled();
    expect(
      screen.getByTestId('discord-team-channels-move-teams'),
    ).toBeDisabled();
  });
  it('does not let a completed local job hide another staff member running a job', () => {
    currentJob = job('done');
    data.job = { ...job('running'), job_id: 'another-job' };
    mount();
    expect(screen.getByTestId('discord-team-channels-create')).toBeDisabled();
  });
  it('refreshes the channel list once the tracked job finishes', async () => {
    const view = mount();
    const spy = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(screen.getByTestId('discord-team-channels-move-teams'));
    await waitFor(() => expect(mocks.job).toHaveBeenCalledWith('new-job'));
    expect(spy).not.toHaveBeenCalled();
    currentJob = { ...job('done'), job_id: 'new-job' };
    view.rerender(tree());
    await waitFor(() =>
      expect(spy).toHaveBeenCalledWith({
        queryKey: teamChannelKeys.scope({ kind: 'tournament', id: 7 }),
      }),
    );
  });
  it('keeps the settings link aligned with the server management section id', () => {
    expect(SERVER_MANAGEMENT_SETTINGS).toBe(SERVER_MANAGEMENT_SECTION_ID);
  });
  it('moves to teams and returns to the configured lobby through separate actions', async () => {
    data.lobby = { id: '100000000000000002', name: 'Lobby' };
    const view = mount();
    fireEvent.click(screen.getByTestId('discord-team-channels-move-teams'));
    await waitFor(() =>
      expect(mocks.mutate).toHaveBeenCalledWith({ action: 'move_to_teams' }),
    );
    view.unmount();
    mount();
    fireEvent.click(screen.getByTestId('discord-team-channels-move-lobby'));
    await waitFor(() =>
      expect(mocks.mutate).toHaveBeenCalledWith({ action: 'move_to_lobby' }),
    );
  });
});
