import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
  RosterView,
} from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';

let nextId = 1000;

export function makeEntry(overrides: Partial<RosterEntry> = {}): RosterEntry {
  const signup = overrides.signup ?? nextId++;
  return {
    signup,
    user: signup + 5000,
    status: 'confirmed',
    commitment: 'main',
    fill_tier: null,
    placement_locked: false,
    forced: false,
    priority_role_id: '',
    line_seq: signup,
    signed_up_at: '2027-01-01T12:00:00Z',
    placed_at: '2027-01-01T12:05:00Z',
    in_special_seat: false,
    seat_kind: null,
    ...overrides,
  };
}

export function makeSeat(
  overrides: Partial<RosterSeatView> = {},
): RosterSeatView {
  return {
    id: overrides.id ?? nextId++,
    kind: 'reserved',
    label: '',
    role_id: '',
    role_name: '',
    role_color: 0,
    signup: null,
    held_for_discord_id: '',
    held_for_note: '',
    ...overrides,
  };
}

export function makeRoster(
  overrides: Partial<RosterListView> = {},
): RosterListView {
  const id = overrides.id ?? nextId++;
  return {
    id,
    key: 'upper',
    name: 'Upper',
    capacity: 10,
    special_seats: 0,
    general_capacity: 10,
    open_seats: 10,
    main: [],
    fill: [],
    seats: [],
    held: [],
    ...overrides,
  };
}

export function makeView(overrides: Partial<RosterView> = {}): RosterView {
  return {
    rosters: [makeRoster()],
    awaiting_sort: [],
    out_of_range: [],
    ...overrides,
  };
}

export function makeSignup(
  entry: RosterEntry,
  overrides: Partial<EventSignupType> = {},
): EventSignupType {
  return {
    id: entry.signup,
    event: 1,
    user: entry.user,
    username: `player-${entry.user}`,
    user_avatar: null,
    user_data: {
      pk: entry.user,
      username: `player-${entry.user}`,
      nickname: null,
      avatar: null,
      discordId: null,
      discordNickname: null,
      positions: null,
      steam_account_id: null,
      avatarUrl: null,
    },
    dota_profile: null,
    org_user_mmr: null,
    org_user_pk: null,
    organization: null,
    suggested_mmr: null,
    suggested_mmr_range: null,
    suggested_mmr_range_source: 'none',
    event_team: null,
    signup_type: 'player',
    status: entry.status,
    waitlist_position: null,
    created_at: entry.signed_up_at ?? '2027-01-01T12:00:00Z',
    updated_at: entry.signed_up_at ?? '2027-01-01T12:00:00Z',
    signed_up_at: entry.signed_up_at,
    commitment: entry.commitment as EventSignupType['commitment'],
    rsvp_class: 'standard',
    first_signed_up_at: entry.signed_up_at,
    line_rank: null,
    roster: null,
    placement: 'none',
    fill_tier: entry.fill_tier,
    placement_locked: entry.placement_locked,
    forced: entry.forced,
    priority_role_id: entry.priority_role_id,
    placed_at: entry.placed_at,
    ...overrides,
  };
}
