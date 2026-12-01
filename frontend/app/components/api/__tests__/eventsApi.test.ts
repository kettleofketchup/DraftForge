import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { get, post, remove } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  remove: vi.fn(),
}));

vi.mock('~/components/api/axios', () => ({
  default: { get, post, delete: remove },
}));

import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';

import {
  cancelEvent,
  deleteEvent,
  EventSignupRecordsConflict,
  getDiscordChannels,
  getDiscordRoles,
  getEvent,
  getEvents,
} from '../eventsAPI';

const staffUser = {
  pk: 7,
  username: 'hostuser',
  nickname: null,
  discordNickname: 'Host',
  guildNickname: null,
  avatarUrl: 'https://cdn.discordapp.com/avatars/7/abc.png',
};

const listItem = {
  discord_management_enabled: false,
  can_manage_discord_channels: false,
  id: 12,
  organization: 3,
  organization_name: 'Test Org',
  name: 'Friday Inhouse',
  scheduled_at: '2026-11-27T01:00:00Z',
  ends_at: null,
  state: 'signups_open',
  game_type: 1,
  tournament_name: '',
  tournament_league: null,
  tournament_type: 'double_elimination',
  draft_type: 'snake',
  people_per_team: 5,
  number_of_teams: 2,
  signup_count: 9,
  confirmed_count: 4,
  event_repeater: 2,
  is_off_schedule: false,
  discord_announcement: true,
  discord_announcement_hours: 24,
  discord_announcement_channel_id: '1234567890',
  discord_signup_reminder: true,
  discord_signup_reminder_hours: 48,
  discord_confirm_attendance: false,
  discord_confirm_attendance_hours: 2,
  discord_profile_reminder: false,
  discord_profile_reminder_hours: 24,
  discord_start_mention: false,
  discord_start_mention_minutes: 15,
  ready_check_scope: 'main_only',
  ready_check_open_minutes: 30,
  ready_check_escalation_minutes: 15,
  ready_check_close_minutes: 5,
  ready_check_chase_minutes: null,
  ready_check_min_completion_pct: 50,
  ready_check_low_completion_action: 'non_binding',
  ready_check_notify_on_signup: true,
  ready_check_drop_notice: true,
  start_cull_enabled: false,
  start_cull_minutes_after: 10,
  post_cull_fill_mode: 'line_order',
  event_voice_channel_id: '',
  voice_presence_confirms: false,
  user_can_manage: true,
  user_can_manage_event_staff: false,
  manage_viewer_pk: 7,
};

const detail = {
  ...listItem,
  user_can_manage: false,
  user_can_manage_event_staff: false,
  user_is_event_operator: true,
  event_repeater_name: 'Weekly Inhouse',
  description: '<p>Bring snacks</p>',
  signups_open_at: '2026-11-24T01:00:00Z',
  host: staffUser,
  helpers: [{ ...staffUser, pk: 8, username: 'helper' }],
  contributions_awarded_at: null,
  conduct_finalized_at: null,
  tournament: null,
  created_by: 7,
  created_at: '2026-11-20T10:00:00.123456Z',
  updated_at: '2026-11-21T10:00:00.123456Z',
  tournament_date: null,
  game_mode: 'captains_mode',
  custom_game_name: '',
  captains_draft_time: 10,
  lobby_steam_league_id: null,
  draft_timer_enabled: true,
  draft_grace_time_ms: 30000,
  draft_reserve_time_ms: 30000,
  draft_timeout_action: 'skip_turn',
  hero_timer_enabled: true,
  hero_grace_time_ms: 30000,
  hero_reserve_time_ms: 90000,
  timezone: 'America/New_York',
  min_players: null,
  max_players: 10,
  signup_deadline_hours: null,
  allow_team_signups: false,
  allow_user_signups: true,
  auto_approve: false,
  auto_confirm: false,
  require_mmr_verified: false,
  require_steam_id: true,
  require_profile_complete: false,
  roll_call_enabled: true,
  roll_call_mode: 'manual',
  allow_active_mmr: true,
  allow_previous_rank: true,
  allow_battlecup_rating: false,
  signup_open_mode: 'scheduled',
  signups_open_hours_before: 72,
  discord_create_event: true,
  discord_sync_signups: true,
  discord_event_title: '',
  discord_event_description: '',
  discord_event_info: '',
  discord_mark_interested: true,
  discord_post_signups: false,
  discord_post_signups_channel_id: '',
  discord_confirm_attendance_channel_id: '2234567890',
  discord_profile_reminder_channel_id: '',
  discord_new_event_channel_id: '3234567890',
  discord_announcement_role_ids: ['555'],
  discord_signup_role_ids: [],
  discord_start_mention_scope: 'all_active',
  discord_require_rank_screenshot: false,
  discord_require_battlecup_screenshot: false,
  min_mmr: null,
  auto_create_hero_drafts: false,
  discord_send_draft_link: true,
  discord_send_herodraft_link: true,
  dota_lobby_mode: 'off',
  dota_lobby_launch: 'manual',
  dota_lobby_region: '',
  discord_send_lobby_info: false,
  dota_lobby_password_mode: 'random',
  can_review_captains: true,
  pending_captain_reviews: 2,
};

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  remove.mockReset();
});

function httpError(status: number, data: unknown): AxiosError {
  const headers = new AxiosHeaders();
  const response: AxiosResponse = {
    status,
    statusText: String(status),
    data,
    headers,
    config: { headers },
  };
  return new AxiosError(
    `Request failed with status code ${status}`,
    'ERR_BAD_REQUEST',
    { headers },
    undefined,
    response,
  );
}

describe('anonymous event Discord channel flags', () => {
  it('defaults detail flags to false for a cached anonymous payload', async () => {
    const {
      discord_management_enabled: _enabled,
      can_manage_discord_channels: _allowed,
      ...cached
    } = detail;
    get.mockResolvedValue({
      data: { ...cached, user_can_manage: false, manage_viewer_pk: null },
    });
    expect(await getEvent(12)).toMatchObject({
      discord_management_enabled: false,
      can_manage_discord_channels: false,
    });
  });
  it('defaults list flags to false for a cached anonymous payload', async () => {
    const {
      discord_management_enabled: _enabled,
      can_manage_discord_channels: _allowed,
      ...cached
    } = listItem;
    get.mockResolvedValue({
      data: [{ ...cached, user_can_manage: false, manage_viewer_pk: null }],
    });
    expect(await getEvents()).toEqual([
      expect.objectContaining({
        discord_management_enabled: false,
        can_manage_discord_channels: false,
      }),
    ]);
  });
  it('preserves the server-derived flags in both detail and list payloads', async () => {
    const flags = {
      discord_management_enabled: true,
      can_manage_discord_channels: true,
    };
    get
      .mockResolvedValueOnce({ data: { ...detail, ...flags } })
      .mockResolvedValueOnce({ data: [{ ...listItem, ...flags }] });
    expect(await getEvent(12)).toMatchObject(flags);
    expect(await getEvents()).toEqual([expect.objectContaining(flags)]);
  });
});

describe('getEvents', () => {
  it('parses the slim list payload', async () => {
    get.mockResolvedValue({ data: [listItem] });
    await expect(getEvents({ organization: 3 })).resolves.toEqual([listItem]);
    expect(get).toHaveBeenCalledWith('/events/?organization=3');
  });

  it('parses an anonymous list item without the viewer flags', async () => {
    const {
      user_can_manage: _m,
      user_can_manage_event_staff: _s,
      ...anon
    } = listItem;
    get.mockResolvedValue({ data: [anon] });
    await expect(getEvents()).resolves.toEqual([anon]);
  });

  it('rejects a list item that drifted from the serializer', async () => {
    get.mockResolvedValue({ data: [{ ...listItem, signup_count: '9' }] });
    await expect(getEvents()).rejects.toBeInstanceOf(ZodError);
  });

  it('rejects a body that is not a list', async () => {
    get.mockResolvedValue({ data: { results: [listItem] } });
    await expect(getEvents()).rejects.toBeInstanceOf(ZodError);
  });
});

describe('getEvent', () => {
  it('parses the detail payload', async () => {
    get.mockResolvedValue({ data: detail });
    await expect(getEvent(12)).resolves.toEqual(detail);
    expect(get).toHaveBeenCalledWith('/events/12/');
  });

  it('accepts a single event whose stored signup reminder is still on', async () => {
    const single = {
      ...detail,
      event_repeater: null,
      event_repeater_name: null,
      discord_signup_reminder: true,
    };
    get.mockResolvedValue({ data: single });
    await expect(getEvent(12)).resolves.toEqual(single);
  });

  it('rejects a detail payload with an unknown state', async () => {
    get.mockResolvedValue({ data: { ...detail, state: 'archived' } });
    await expect(getEvent(12)).rejects.toBeInstanceOf(ZodError);
  });

  it('rejects a detail payload missing a serializer field', async () => {
    const { helpers: _h, ...missing } = detail;
    get.mockResolvedValue({ data: missing });
    await expect(getEvent(12)).rejects.toBeInstanceOf(ZodError);
  });
});

describe('deleteEvent', () => {
  it('sends an unconfirmed DELETE by default and for false', async () => {
    remove.mockResolvedValue({ status: 204, data: undefined });
    await expect(deleteEvent(41)).resolves.toBeUndefined();
    await expect(deleteEvent(41, { confirm: false })).resolves.toBeUndefined();
    expect(remove.mock.calls).toEqual([['/events/41/'], ['/events/41/']]);
  });

  it('sends confirm=true only for an explicit confirmation', async () => {
    remove.mockResolvedValue({ status: 204, data: undefined });
    await deleteEvent(41, { confirm: true });
    expect(remove).toHaveBeenCalledExactlyOnceWith('/events/41/', {
      params: { confirm: 'true' },
    });
  });

  it('turns the signup-record 409 into a typed conflict without retrying', async () => {
    remove.mockRejectedValue(
      httpError(409, { error: 'has_signup_records', count: 24 }),
    );
    const error = await deleteEvent(41).catch((err: unknown) => err);
    expect(error).toBeInstanceOf(EventSignupRecordsConflict);
    expect((error as EventSignupRecordsConflict).count).toBe(24);
    expect(remove).toHaveBeenCalledOnce();
  });

  it.each([
    ['missing count', { error: 'has_signup_records' }],
    ['negative count', { error: 'has_signup_records', count: -1 }],
    ['fractional count', { error: 'has_signup_records', count: 1.5 }],
    ['string count', { error: 'has_signup_records', count: '3' }],
    ['different error', { error: 'other', count: 3 }],
  ])(
    'keeps a malformed 409 (%s) as an ordinary error',
    async (_label, body) => {
      const failure = httpError(409, body);
      remove.mockRejectedValue(failure);
      await expect(deleteEvent(41)).rejects.toBe(failure);
      expect(remove).toHaveBeenCalledOnce();
    },
  );

  it('keeps a non-409 response with conflict-shaped data as ordinary', async () => {
    const failure = httpError(403, { error: 'has_signup_records', count: 3 });
    remove.mockRejectedValue(failure);
    await expect(deleteEvent(41, { confirm: true })).rejects.toBe(failure);
  });
});

describe('cancelEvent', () => {
  it('accepts a persisted single event with a stored signup reminder', async () => {
    post.mockResolvedValue({
      data: {
        ...detail,
        state: 'cancelled',
        event_repeater: null,
        event_repeater_name: null,
        discord_signup_reminder: true,
      },
    });
    await expect(cancelEvent(12)).resolves.toMatchObject({
      id: 12,
      state: 'cancelled',
    });
  });

  it('posts an empty body for legacy callers and parses the event', async () => {
    post.mockResolvedValue({ data: { ...detail, state: 'cancelled' } });
    await expect(cancelEvent(12)).resolves.toMatchObject({
      id: 12,
      state: 'cancelled',
    });
    expect(post).toHaveBeenCalledExactlyOnceWith('/events/12/cancel/', {});
  });

  it('sends a supplied reason', async () => {
    post.mockResolvedValue({ data: { ...detail, state: 'cancelled' } });
    await cancelEvent(12, { reason: 'Schedule changed' });
    expect(post).toHaveBeenCalledExactlyOnceWith('/events/12/cancel/', {
      reason: 'Schedule changed',
    });
  });

  it('rejects a malformed cancellation response', async () => {
    post.mockResolvedValue({ data: { ...detail, state: 'archived' } });
    await expect(cancelEvent(12)).rejects.toBeInstanceOf(ZodError);
  });
});

describe('Discord listing metadata', () => {
  it('parses category channels and their parent IDs', async () => {
    const channels = [
      {
        id: '1',
        name: 'Category',
        type: 4,
        type_label: 'category',
        parent_id: null,
      },
      { id: '2', name: 'Voice', type: 2, type_label: 'voice', parent_id: '1' },
    ];
    get.mockResolvedValue({ data: { channels } });
    expect(await getDiscordChannels(3, true, 'category')).toEqual(channels);
    expect(get).toHaveBeenCalledWith(
      '/discord/organizations/3/channels/?refresh=true&kind=category',
    );
  });

  it('keeps legacy channel payloads valid', async () => {
    const channels = [{ id: '1', name: 'Text', type: 0, type_label: 'text' }];
    get.mockResolvedValue({ data: { channels } });
    expect(await getDiscordChannels(3)).toEqual(channels);
  });

  it('preserves optional role permissions and hierarchy metadata', async () => {
    const roles = [
      {
        id: '3',
        name: 'Role',
        color: 0,
        mentionable: false,
        position: 1,
        permissions: '8',
        above_bot: true,
      },
    ];
    get.mockResolvedValue({ data: { roles } });
    expect(await getDiscordRoles(3)).toEqual(roles);
  });

  it('keeps legacy role payloads valid', async () => {
    const roles = [
      { id: '3', name: 'Role', color: 0, mentionable: false, position: 1 },
    ];
    get.mockResolvedValue({ data: { roles } });
    expect(await getDiscordRoles(3)).toEqual(roles);
  });

  it('rejects malformed channel parent IDs and role permission strings', async () => {
    get.mockResolvedValue({
      data: {
        channels: [
          {
            id: '1',
            name: 'Voice',
            type: 2,
            type_label: 'voice',
            parent_id: 1,
          },
        ],
      },
    });
    await expect(getDiscordChannels(3)).rejects.toThrow(ZodError);
    get.mockResolvedValue({
      data: {
        roles: [
          {
            id: '3',
            name: 'Role',
            color: 0,
            mentionable: false,
            position: 1,
            permissions: 8,
          },
        ],
      },
    });
    await expect(getDiscordRoles(3)).rejects.toThrow(ZodError);
  });
});
