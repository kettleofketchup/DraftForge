// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useUserCacheStore } from '~/store/userCacheStore';
import { DiscordTeamChannelsPanel } from '../DiscordTeamChannelsPanel';
import type { JobStatus, TeamChannelsResponse } from '../schemas';
import { job } from './fixtures';

const mocks = vi.hoisted(() => ({
  channels: vi.fn(),
  action: vi.fn(),
  job: vi.fn(),
  mutate: vi.fn(),
}));
vi.mock('../queries', () => ({
  useTeamChannels: mocks.channels,
  useTeamChannelAction: mocks.action,
  useDiscordJob: mocks.job,
}));

const category = {
  id: 1,
  channel_id: '100000000000000001',
  name: 'Tournament rooms',
  lobby_channel_id: null,
};
let data: TeamChannelsResponse;
let currentJob: JobStatus | undefined;
function mount(admin = false) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <DiscordTeamChannelsPanel
            scope={{ kind: 'tournament', id: 7 }}
            orgId={4}
            viewerIsOrgAdmin={admin}
          />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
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
        members: [{ user_pk: 11, linked: true }],
      },
    ],
    records: [],
    job: null,
  };
  mocks.channels.mockImplementation(() => ({ data }));
  mocks.job.mockImplementation(() => ({ data: currentJob }));
  mocks.action.mockReturnValue({ mutateAsync: mocks.mutate, isPending: false });
  mocks.mutate.mockResolvedValue({ job_id: 'new-job' });
});

describe('DiscordTeamChannelsPanel', () => {
  it('lists team sizes and creates channels with the selected category and lobby option', async () => {
    mount();
    expect(screen.getByText('Team One')).toBeInTheDocument();
    expect(screen.getByText(/5 slots/)).toBeInTheDocument();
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
  it.each(['queued', 'running'] as const)(
    'disables every action during a %s job',
    (state) => {
      data.job = job(state);
      mount();
      for (const action of ['create', 'move-teams', 'move-lobby', 'remove'])
        expect(
          screen.getByTestId(`discord-team-channels-${action}`),
        ).toBeDisabled();
    },
  );
  it('disables return with staff guidance when no lobby is configured', () => {
    mount();
    expect(
      screen.getByTestId('discord-team-channels-move-lobby'),
    ).toBeDisabled();
    expect(
      screen.getByText(/Ask an org admin to pick a lobby channel/),
    ).toBeInTheDocument();
  });
  it('links admins to the server management section when the lobby is missing', () => {
    mount(true);
    expect(
      screen.getByRole('link', {
        name: /Pick a lobby channel in Server management/,
      }),
    ).toHaveAttribute(
      'href',
      '/organizations/4?settings=discord-server-management',
    );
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
  it('renders move outcomes with the shared user avatar and display name', () => {
    currentJob = {
      ...job('partial'),
      kind: 'move_to_teams',
      moves: [
        { user_pk: 11, outcome: 'outside_category', detail: null },
        { user_pk: 12, outcome: 'moved', detail: null },
      ],
    };
    mount();
    expect(
      screen.getByTestId('discord-team-channels-report'),
    ).toHaveTextContent('Outside category 1');
    const row = screen.getByTestId('discord-team-channels-report-user-11');
    expect(row).toHaveTextContent('Eleven');
    expect(row).toHaveTextContent('Outside category');
    expect(row.querySelector('img, [data-slot="avatar"]')).not.toBeNull();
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
    expect(screen.getByText(/Old Team/)).toBeInTheDocument();
    expect(
      screen.getByText(/remove it in Discord when empty/),
    ).toBeInTheDocument();
  });
  it('shows the earliest active cleanup deadline in local time', () => {
    data.records = ['2026-12-02T12:00:00Z', '2026-12-01T12:00:00Z'].map(
      (date, i) => ({
        id: i,
        kind: 'team_voice',
        state: 'active',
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
    expect(
      screen.getByTestId('discord-team-channels-cleanup'),
    ).toHaveTextContent(new Date('2026-12-01T12:00:00Z').toLocaleString());
    expect(
      screen.getByTestId('discord-team-channels-cleanup'),
    ).toHaveTextContent('only when empty');
  });
  it('keeps channels while the tournament is in progress', () => {
    data.in_progress = true;
    mount();
    expect(
      screen.getByTestId('discord-team-channels-cleanup'),
    ).toHaveTextContent('Kept while the tournament is in progress');
  });
  it('does not expose controls when management is no longer allowed', () => {
    data.can_manage = false;
    mount();
    expect(
      screen.queryByTestId('discord-team-channels-create'),
    ).not.toBeInTheDocument();
  });
});

it('keeps every button disabled after accepting a job until its status arrives', async () => {
  mount();
  fireEvent.click(screen.getByTestId('discord-team-channels-create'));
  await waitFor(() => expect(mocks.job).toHaveBeenCalledWith('new-job'));
  expect(screen.getByTestId('discord-team-channels-create')).toBeDisabled();
  expect(screen.getByTestId('discord-team-channels-move-teams')).toBeDisabled();
});

it('does not let a completed local job hide another staff member running a job', () => {
  currentJob = job('done');
  data.job = { ...job('running'), job_id: 'another-job' };
  mount();
  expect(screen.getByTestId('discord-team-channels-create')).toBeDisabled();
});

it('reports the people moved as well as the people skipped', () => {
  currentJob = {
    ...job('done'),
    kind: 'move_to_teams',
    moves: [{ user_pk: 11, outcome: 'moved', detail: null }],
  };
  mount();
  expect(
    screen.getByTestId('discord-team-channels-report-user-11'),
  ).toHaveTextContent('Eleven');
  expect(
    screen.getByTestId('discord-team-channels-report-user-11'),
  ).toHaveTextContent('Moved');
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
