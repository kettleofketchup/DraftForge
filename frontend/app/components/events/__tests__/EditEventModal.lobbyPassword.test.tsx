// @vitest-environment jsdom
process.env.TZ = 'Europe/Berlin';

import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { I18nextProvider } from 'react-i18next';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { createI18nInstance } from '~/i18n/config';
import { TestQueryClientProvider } from '~/test/TestQueryClientProvider';
import type { EventType } from '../schemas';

// Mutation seam: the PATCH body is the assertion target.
const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock('~/hooks/useEvent', () => ({
  useUpdateEventMutation: () => ({ mutateAsync, isPending: false }),
}));

// The event's password is read from its staff-only endpoint.
const savedPassword = vi.hoisted(() => ({ current: undefined as unknown }));
const regenerate = vi.hoisted(() => vi.fn());
vi.mock('~/hooks/useLobbyPassword', () => ({
  useEventLobbyPassword: () => ({ data: savedPassword.current }),
  useRegenerateEventLobbyPassword: () => ({
    mutateAsync: regenerate,
    isPending: false,
  }),
}));

vi.mock('~/components/league/LeagueCombobox', () => ({
  LeagueCombobox: () => null,
}));

// Heavy fields these tests never use; rendering them timed tests out under load.
vi.mock('../form/fields/TimezoneField', () => ({ TimezoneField: () => null }));

// Each describe mounts only the heavy tabs its tests use.
const stubbed = vi.hoisted(() => ({ tournament: false, lobby: false }));
vi.mock('../form/sections/EventTournamentFields', async (importOriginal) => {
  const { EventTournamentFields } =
    await importOriginal<
      typeof import('../form/sections/EventTournamentFields')
    >();
  return {
    EventTournamentFields: (
      props: Parameters<typeof EventTournamentFields>[0],
    ) => (stubbed.tournament ? null : <EventTournamentFields {...props} />),
  };
});
vi.mock('../form/sections/EventLobbyFields', async (importOriginal) => {
  const { EventLobbyFields } =
    await importOriginal<typeof import('../form/sections/EventLobbyFields')>();
  return {
    EventLobbyFields: (props: Parameters<typeof EventLobbyFields>[0]) =>
      stubbed.lobby ? null : <EventLobbyFields {...props} />,
  };
});

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { EditEventModal } from '../EditEventModal';

Element.prototype.scrollIntoView ??= vi.fn();

const searchHits = (prefix: string) =>
  screen.queryAllByTestId(`${prefix}-search-hit`).map((el) => {
    const [label, section] = [...el.querySelectorAll('span')].map(
      (s) => s.textContent,
    );
    return { el, label, section };
  });

// FormDialog renders a Radix ScrollArea, which jsdom cannot satisfy.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

function Wrapper({ children }: { children: React.ReactNode }) {
  return (
    <TestQueryClientProvider>
      <I18nextProvider i18n={createI18nInstance('en')}>
        <TooltipProvider>{children}</TooltipProvider>
      </I18nextProvider>
    </TestQueryClientProvider>
  );
}

const event: EventType = {
  id: 11,
  organization: 1,
  organization_name: 'Org',
  event_repeater: null,
  event_repeater_name: null,
  name: 'Night 4',
  description: '',
  scheduled_at: '2026-12-01T19:00:00Z',
  signups_open_at: null,
  state: 'upcoming',
  tournament: 5,
  created_by: 1,
  created_at: '2026-11-01T00:00:00Z',
  updated_at: '2026-11-01T00:00:00Z',
  signup_count: 0,
  confirmed_count: 0,
  tournament_name: 'Night 4 Cup',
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
  allow_on_behalf_signups: false,
  line_withdraw_forfeits: true,
  line_switch_restamps: true,
  staff_reason_policy: 'optional',
  allow_spot_transfer: false,
  auto_approve: true,
  auto_confirm: false,
  require_mmr_verified: false,
  require_steam_id: false,
  require_profile_complete: false,
  require_steam_id_for_steam_games: false,
  require_steam_id_when_skill_gated: false,
  require_validated_proof: false,
  proof_max_age_days: 30,
  roll_call_enabled: false,
  roll_call_mode: 'manual',
  signup_open_mode: 'manual',
  signups_open_hours_before: 72,
  allow_active_mmr: true,
  allow_previous_rank: true,
  allow_battlecup_rating: true,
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
  discord_confirm_attendance_channel_id: '',
  discord_profile_reminder_channel_id: '',
  discord_new_event_channel_id: '',
  discord_announcement_hours: 24,
  discord_announcement_role_ids: [],
  discord_signup_role_ids: [],
  discord_start_mention: false,
  discord_start_mention_minutes: 15,
  discord_start_mention_scope: 'all_active' as const,
  discord_require_rank_screenshot: false,
  discord_require_battlecup_screenshot: false,
  min_mmr: null,
  is_off_schedule: false,
  dota_lobby_mode: 'auto',
  dota_lobby_launch: 'manual',
  dota_lobby_region: '',
  discord_send_lobby_info: false,
  dota_lobby_password_mode: 'random',
  user_can_manage: true,
  ends_at: null,
  host: null,
  helpers: [],
  contributions_awarded_at: null,
  user_can_manage_event_staff: false,
  user_is_event_operator: true,
};

const fixedEvent: EventType = { ...event, dota_lobby_password_mode: 'fixed' };

function renderModal(e: EventType) {
  return render(<EditEventModal event={e} open onOpenChange={() => {}} />, {
    wrapper: Wrapper,
  });
}

async function submittedBody() {
  fireEvent.click(screen.getByTestId('form-dialog-submit'));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalled());
  return mutateAsync.mock.calls[0][0];
}

describe('EditEventModal lobby password', () => {
  beforeEach(() => {
    Object.assign(stubbed, { tournament: true, lobby: false });
    mutateAsync.mockClear();
    regenerate.mockReset();
    savedPassword.current = undefined;
  });

  it('prefills a fixed password from the staff endpoint and sends it', async () => {
    savedPassword.current = {
      mode: 'fixed',
      password: 'night4',
      source: 'event',
      can_manage: true,
    };
    renderModal(fixedEvent);
    await waitFor(() =>
      expect(screen.getByTestId('lobby-password-input')).toHaveValue('night4'),
    );
    expect(await submittedBody()).toMatchObject({
      dota_lobby_password_mode: 'fixed',
      dota_lobby_password: 'night4',
    });
  });

  it('keeps a fixed password it could not load instead of blocking the save', async () => {
    renderModal(fixedEvent);
    expect(screen.getByTestId('lobby-password-input')).toHaveValue('');
    const body = await submittedBody();
    expect(body.dota_lobby_password_mode).toBe('fixed');
    expect(body).not.toHaveProperty('dota_lobby_password');
    expect(body).not.toHaveProperty('dota_lobby_password_saved');
  });

  it('refills the fixed password after the event prop changes', async () => {
    savedPassword.current = {
      mode: 'fixed',
      password: 'night4',
      source: 'event',
      can_manage: true,
    };
    const { rerender } = renderModal(fixedEvent);
    await waitFor(() =>
      expect(screen.getByTestId('lobby-password-input')).toHaveValue('night4'),
    );
    rerender(
      <EditEventModal
        event={{ ...fixedEvent, name: 'Night 4 (moved)' }}
        open
        onOpenChange={() => {}}
      />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('lobby-password-input')).toHaveValue('night4'),
    );
  });

  it('sends no password in random mode', async () => {
    savedPassword.current = {
      mode: 'random',
      password: 'abcd2345wxyz',
      source: 'event',
      can_manage: true,
    };
    renderModal(event);
    const body = await submittedBody();
    expect(body.dota_lobby_password_mode).toBe('random');
    expect(body).not.toHaveProperty('dota_lobby_password');
  });

  it('regenerates a random password', async () => {
    savedPassword.current = {
      mode: 'random',
      password: 'abcd2345wxyz',
      source: 'event',
      can_manage: true,
    };
    regenerate.mockResolvedValue({
      mode: 'random',
      password: 'newpw2345abc',
      can_manage: true,
    });
    renderModal(event);
    fireEvent.click(screen.getByTestId('lobby-password-regenerate'));
    await waitFor(() => expect(regenerate).toHaveBeenCalledOnce());
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('notes the series cascade on an on-schedule series event only', () => {
    savedPassword.current = {
      mode: 'fixed',
      password: 'night4',
      source: 'event',
      can_manage: true,
    };
    const { unmount } = renderModal({ ...fixedEvent, event_repeater: 3 });
    expect(screen.getByTestId('lobby-password-from-series')).toHaveTextContent(
      /overrides its series/,
    );
    unmount();
    renderModal({ ...fixedEvent, event_repeater: 3, is_off_schedule: true });
    expect(
      screen.queryByTestId('lobby-password-from-series'),
    ).not.toBeInTheDocument();
  });
});

describe('EditEventModal end time', () => {
  const timed: EventType = {
    ...event,
    scheduled_at: '2026-11-15T01:00:00Z',
    ends_at: '2026-11-15T03:00:00Z',
  };

  beforeEach(() => {
    Object.assign(stubbed, { tournament: true, lobby: true });
    mutateAsync.mockClear();
  });

  it('runs under a non-UTC browser zone', () => {
    expect(new Date('2026-11-14T12:00:00Z').getTimezoneOffset()).toBe(-60);
  });

  it('prefills start and end in the event timezone and sends ends_at as UTC', async () => {
    renderModal(timed);
    await waitFor(() =>
      expect(screen.getByTestId('event-scheduled-input')).toHaveValue(
        '2026-11-14T20:00',
      ),
    );
    expect(screen.getByTestId('event-end-datetime-input')).toHaveValue(
      '2026-11-14T22:00',
    );
    expect(await submittedBody()).toMatchObject({
      scheduled_at: '2026-11-15T01:00:00.000Z',
      ends_at: '2026-11-15T03:00:00.000Z',
    });
  });

  it('sends ends_at null once the end is cleared', async () => {
    renderModal(timed);
    const end = screen.getByTestId('event-end-datetime-input');
    await waitFor(() => expect(end).toHaveValue('2026-11-14T22:00'));
    fireEvent.change(end, { target: { value: '' } });
    const body = await submittedBody();
    expect(body.ends_at).toBeNull();
    expect(body).not.toHaveProperty('event_ends_at');
  });
});

describe('EditEventModal draft settings', () => {
  beforeEach(() => {
    Object.assign(stubbed, { tournament: false, lobby: true });
    mutateAsync.mockClear();
    savedPassword.current = undefined;
  });

  it('shows saved ms as seconds and sends edits back as flat ms fields', async () => {
    renderModal({
      ...event,
      draft_type: 'snake',
      draft_timer_enabled: true,
      draft_grace_time_ms: 20000,
      draft_reserve_time_ms: 40000,
      draft_timeout_action: 'skip_turn',
      hero_timer_enabled: true,
      hero_grace_time_ms: 25000,
      hero_reserve_time_ms: 60000,
    });
    expect(screen.getByTestId('draft-settings-team-grace-s')).toHaveValue(20);
    expect(screen.getByTestId('draft-settings-hero-reserve-s')).toHaveValue(60);
    fireEvent.change(screen.getByTestId('draft-settings-hero-grace-s'), {
      target: { value: '45' },
    });
    fireEvent.click(screen.getByTestId('draft-settings-team-timer-enabled'));

    const body = await submittedBody();
    expect(body).toMatchObject({
      draft_type: 'snake',
      draft_timer_enabled: false,
      draft_grace_time_ms: 20000,
      draft_reserve_time_ms: 40000,
      draft_timeout_action: 'skip_turn',
      hero_timer_enabled: true,
      hero_grace_time_ms: 45000,
      hero_reserve_time_ms: 60000,
    });
    expect(body).not.toHaveProperty('draft_grace_time_s');
    expect(body).not.toHaveProperty('hero_reserve_time_s');
  });

  it('defaults draft settings for an event without them', async () => {
    renderModal(event);
    expect(await submittedBody()).toMatchObject({
      draft_timer_enabled: true,
      draft_grace_time_ms: 30000,
      draft_reserve_time_ms: 30000,
      hero_timer_enabled: true,
      hero_grace_time_ms: 30000,
      hero_reserve_time_ms: 90000,
    });
  });
});

describe('EditEventModal tabs and payload parity', () => {
  beforeEach(() => {
    Object.assign(stubbed, { tournament: false, lobby: true });
    mutateAsync.mockClear();
    savedPassword.current = undefined;
  });

  it('renders every event tab with its testid', () => {
    renderModal(event);
    for (const tab of ['event', 'tournament', 'lobby', 'approval', 'discord']) {
      expect(screen.getByTestId(`edit-event-tab-${tab}`)).toBeInTheDocument();
    }
    expect(screen.getByTestId('edit-event-tab-event')).toHaveAttribute(
      'data-state',
      'active',
    );
  });

  it('finds signup rules under the Eligibility section and jumps to them', async () => {
    renderModal(event);
    fireEvent.change(screen.getByTestId('edit-event-search'), {
      target: { value: 'sign themselves' },
    });
    const result = searchHits('edit-event').find(
      (h) => h.label === 'Members can sign themselves up',
    );
    expect(result?.section).toBe('Eligibility');
    fireEvent.click(result!.el);
    await act(() => new Promise((r) => requestAnimationFrame(r)));
    expect(screen.getByTestId('edit-event-tab-approval')).toHaveAttribute(
      'data-state',
      'active',
    );
  });

  it('sends saved Discord ping roles unchanged', async () => {
    renderModal({
      ...event,
      discord_announcement_role_ids: ['1'],
      discord_signup_role_ids: ['2'],
    });
    expect(await submittedBody()).toMatchObject({
      discord_announcement_role_ids: ['1'],
      discord_signup_role_ids: ['2'],
    });
  });

  it('switches to the Tournament tab when a draft timer is invalid', async () => {
    renderModal({
      ...event,
      draft_timer_enabled: true,
      draft_grace_time_ms: 20000,
    });
    fireEvent.change(screen.getByTestId('draft-settings-team-grace-s'), {
      target: { value: '-5' },
    });
    fireEvent.click(screen.getByTestId('form-dialog-submit'));
    await waitFor(() =>
      expect(screen.getByTestId('edit-event-tab-tournament')).toHaveAttribute(
        'data-state',
        'active',
      ),
    );
    expect(mutateAsync).not.toHaveBeenCalled();
  });
});
