// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventRepeaterType } from '~/components/api/api';
import { TooltipProvider } from '~/components/ui/tooltip';

// Mutation seam: the POST body is the assertion target.
const createSeriesOneOffEvent = vi.fn().mockResolvedValue({ id: 99 });
vi.mock('~/components/api/api', () => ({
  createSeriesOneOffEvent: (...args: unknown[]) =>
    createSeriesOneOffEvent(...args),
  fetchCurrentUser: vi.fn().mockResolvedValue({}),
  getDiscordChannels: vi.fn().mockResolvedValue([]),
  getDiscordRoles: vi.fn().mockResolvedValue([]),
  getLeagues: vi.fn().mockResolvedValue([]),
}));

// No saved series password settings.
vi.mock('~/components/lobby/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/lobby/api')>()),
  getRepeaterLobbyPassword: vi.fn().mockResolvedValue(null),
}));

// Heavy fields these tests never use; rendering them timed tests out under load.
vi.mock('../form/sections/EventTournamentFields', () => ({
  EventTournamentFields: () => null,
}));
vi.mock('../form/sections/EventLobbyFields', () => ({
  EventLobbyFields: () => null,
}));
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));
vi.mock('../ReadyCheckConfigSection', () => ({
  ReadyCheckConfigSection: () => null,
}));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

import { CreateSeriesEventModal } from '../CreateSeriesEventModal';

// FormDialog renders a Radix ScrollArea, which jsdom cannot satisfy.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

// LeagueCombobox calls useMediaQuery, which jsdom does not implement.
window.matchMedia ??= ((query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addListener: () => {},
  removeListener: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  dispatchEvent: () => false,
})) as unknown as typeof window.matchMedia;

function Wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

const repeater = {
  id: 7,
  organization: 1,
  organization_name: 'Org',
  name: 'Sunday Turbo',
  description: 'Weekly turbo night',
  frequency: 'weekly',
  day_of_week: 0,
  time_of_day: '18:00:00',
  starts_at: '2026-01-01',
  ends_at: null,
  generate_days_ahead: 7,
  is_active: true,
  created_by: 1,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  tournament_name: 'Sunday Turbo Cup',
  tournament_league: null,
  tournament_type: 'double_elimination',
  game_type: 1,
  draft_type: 'shuffle',
  game_mode: 'normal',
  custom_game_name: '',
  captains_draft_time: 10,
  lobby_steam_league_id: null,
  people_per_team: 5,
  number_of_teams: null,
  tournament_date: null,
  timezone: 'America/New_York',
  min_players: null,
  max_players: 20,
  signup_deadline_hours: null,
  staff_signup_lead_minutes: null,
  contributor_signup_lead_minutes: null,
  contributor_min_points: 1,
  signup_close_mode: 'roll_call' as const,
  allow_team_signups: false,
  allow_user_signups: true,
  line_withdraw_forfeits: true,
  line_switch_restamps: true,
  staff_reason_policy: 'optional',
  allow_spot_transfer: false,
  auto_approve: true,
  auto_confirm: false,
  require_mmr_verified: false,
  require_steam_id: false,
  require_profile_complete: false,
  roll_call_enabled: false,
  roll_call_mode: 'manual',
  ready_check_scope: 'main_only',
  ready_check_open_minutes: 120,
  ready_check_escalation_minutes: 30,
  ready_check_close_minutes: 10,
  ready_check_chase_minutes: 30,
  ready_check_min_completion_pct: 70,
  ready_check_low_completion_action: 'non_binding',
  ready_check_notify_on_signup: true,
  ready_check_drop_notice: true,
  start_cull_enabled: false,
  start_cull_minutes_after: 1,
  post_cull_fill_mode: 'line_order',
  event_voice_channel_id: '',
  voice_presence_confirms: false,
  signup_open_mode: 'manual' as const,
  signups_open_hours_before: 72,
  allow_active_mmr: true,
  allow_previous_rank: true,
  allow_battlecup_rating: true,
  discord_create_event: false,
  discord_sync_signups: false,
  discord_event_title: '',
  discord_event_description: '',
  discord_event_info: '',
  discord_signup_reminder: true,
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
  discord_confirm_attendance_channel_id: '',
  discord_profile_reminder_channel_id: '',
  discord_new_event_channel_id: '',
  discord_announcement_hours: 24,
  discord_announcement_role_ids: ['111'],
  discord_signup_role_ids: ['222'],
  discord_start_mention: false,
  discord_start_mention_minutes: 15,
  discord_start_mention_scope: 'all_active' as const,
  discord_require_rank_screenshot: false,
  discord_require_battlecup_screenshot: false,
  min_mmr: null,
  discord_notify_new_events: true,
  auto_create_hero_drafts: false,
  discord_send_draft_link: true,
  discord_send_herodraft_link: true,
  next_event_date: null,
  subscriber_count: 3,
  is_subscribed: false,
  host: null,
  helpers: [],
  user_can_manage_event_staff: false,
} satisfies EventRepeaterType;

function renderModal() {
  return render(
    <CreateSeriesEventModal repeater={repeater} open onOpenChange={() => {}} />,
    { wrapper: Wrapper },
  );
}

async function submitWithScheduledAt() {
  fireEvent.change(screen.getByTestId('one-off-scheduled-input'), {
    target: { value: '2026-09-30T20:00' },
  });
  fireEvent.click(screen.getByTestId('form-dialog-submit'));
  await waitFor(() => expect(createSeriesOneOffEvent).toHaveBeenCalled());
}

describe('CreateSeriesEventModal', () => {
  beforeEach(() => {
    createSeriesOneOffEvent.mockClear();
  });

  it('submits with only scheduled_at filled — the prefill covers every schema key', async () => {
    renderModal();
    await submitWithScheduledAt();

    expect(createSeriesOneOffEvent).toHaveBeenCalledWith(
      repeater.id,
      expect.objectContaining({
        name: 'Sunday Turbo',
        timezone: 'America/New_York',
      }),
    );
  });

  it("sends the series' discord_signup_reminder rather than a hard-coded false", async () => {
    renderModal();
    await submitWithScheduledAt();

    expect(createSeriesOneOffEvent.mock.calls[0][1]).toMatchObject({
      discord_signup_reminder: true,
    });
  });

  it('does not render the repeater-only "Post new events" block', async () => {
    renderModal();
    fireEvent.mouseDown(screen.getByTestId('one-off-tab-discord'), {
      button: 0,
    });
    await waitFor(() =>
      expect(screen.getByTestId('one-off-tab-discord')).toHaveAttribute(
        'data-state',
        'active',
      ),
    );
    expect(screen.queryByText('Post new events')).toBeNull();
    expect(screen.queryByText('Message interested users')).toBeNull();
  });

  it('one-off series event shows the signup reminder DM', async () => {
    renderModal();
    fireEvent.mouseDown(screen.getByTestId('one-off-tab-discord'), {
      button: 0,
    });
    const group = await screen.findByTestId(
      'discord-subsection-direct-messages',
    );
    expect(
      within(group).getByTestId('discord-discord_signup_reminder'),
    ).toBeInTheDocument();
    expect(
      within(group).getByTestId('discord-signup-reminder-subscribe-note'),
    ).toBeInTheDocument();
    expect(within(group).queryByRole('alert')).toBeNull();
    expect(
      screen.queryByTestId('discord-direct-messages-series-only'),
    ).toBeNull();
  });
});

describe('CreateSeriesEventModal signup open policy', () => {
  beforeEach(() => {
    createSeriesOneOffEvent.mockClear();
  });

  it("starts from the series' policy and sends it", async () => {
    render(
      <CreateSeriesEventModal
        repeater={{
          ...repeater,
          signup_open_mode: 'scheduled',
          signups_open_hours_before: 48,
        }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByTestId('signup-open-days-input')).toHaveValue(2);
    await submitWithScheduledAt();
    expect(createSeriesOneOffEvent.mock.calls[0][1]).toMatchObject({
      signup_open_mode: 'scheduled',
      signups_open_hours_before: 48,
    });
  });

  it('has one control for opening signups, not a separate checkbox', () => {
    renderModal();
    expect(screen.queryByTestId('one-off-open-signups-checkbox')).toBeNull();
    expect(screen.getAllByTestId('signup-open-section')).toHaveLength(1);
  });

  it.each([
    ['manual', false],
    ['scheduled', false],
    ['immediate', true],
  ] as const)('opens signups on create only for %s=%s', async (mode, open) => {
    render(
      <CreateSeriesEventModal
        repeater={{ ...repeater, signup_open_mode: mode }}
        open
        onOpenChange={() => {}}
      />,
      { wrapper: Wrapper },
    );
    await submitWithScheduledAt();
    expect(createSeriesOneOffEvent.mock.calls[0][1]).toMatchObject({
      signup_open_mode: mode,
      open_signups: open,
    });
  });
});
