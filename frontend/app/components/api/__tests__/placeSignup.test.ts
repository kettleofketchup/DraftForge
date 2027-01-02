import { beforeEach, describe, expect, it, vi } from 'vitest';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('~/components/api/axios', () => ({ default: { get, post } }));

import {
  approveSignup,
  getStaffRosterSeats,
  grantRosterSeat,
  placeSignup,
} from '../eventsAPI';

const signup = {
  id: 5,
  event: 1,
  user: 2,
  username: 'player',
  user_avatar: null,
  user_data: null,
  dota_profile: null,
  org_user_mmr: null,
  org_user_pk: null,
  organization: null,
  suggested_mmr: null,
  suggested_mmr_range: null,
  suggested_mmr_range_source: 'none',
  event_team: null,
  signup_type: 'individual',
  status: 'approved',
  waitlist_position: null,
  created_at: '2026-11-25T00:00:00Z',
  updated_at: '2026-11-25T00:00:00Z',
  signed_up_at: null,
  commitment: 'main',
  rsvp_class: 'standard',
  first_signed_up_at: null,
  line_rank: null,
  roster: 3,
  placement: 'main',
  fill_tier: null,
  placement_locked: true,
  forced: true,
  priority_role_id: '',
  placed_at: null,
};

const seat = {
  id: 9,
  roster: 3,
  kind: 'reserved',
  label: 'Coach',
  role_id: '',
  fill_mode: 'staff_grant',
  maybe_allowed: false,
  held_for_discord_id: '',
  held_for_note: '',
  signup: 5,
  granted_by: null,
  granted_at: null,
};

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  post.mockResolvedValue({ data: signup });
});

describe('placeSignup', () => {
  it('posts the exact path and body and parses the row', async () => {
    const row = await placeSignup(5, {
      roster_key: 'upper',
      list: 'main',
      force_main: true,
      reason: '  late sub  ',
      acknowledged_codes: ['over_capacity'],
    });
    expect(post).toHaveBeenCalledWith('/events/signups/5/place/', {
      roster_key: 'upper',
      list: 'main',
      force_main: true,
      reason: 'late sub',
      acknowledged_codes: ['over_capacity'],
    });
    expect(row).toEqual(signup);
  });

  it('omits an empty reason and empty codes', async () => {
    await placeSignup(5, {
      roster_key: 'lower',
      list: 'fill',
      reason: '   ',
      acknowledged_codes: [],
    });
    expect(post).toHaveBeenCalledWith('/events/signups/5/place/', {
      roster_key: 'lower',
      list: 'fill',
    });
  });

  it('sends the seat id for a seat placement', async () => {
    await placeSignup(5, {
      roster_key: 'upper',
      list: 'seat',
      seat_id: 9,
      reason: 'coach',
    });
    expect(post).toHaveBeenCalledWith('/events/signups/5/place/', {
      roster_key: 'upper',
      list: 'seat',
      seat_id: 9,
      reason: 'coach',
    });
  });

  it('rejects a malformed response', async () => {
    post.mockResolvedValue({ data: { id: 5 } });
    await expect(
      placeSignup(5, { roster_key: 'upper', list: 'main' }),
    ).rejects.toThrow();
  });
});

describe('acknowledged codes on approve and grant', () => {
  it('approve forwards acknowledged_codes', async () => {
    await approveSignup(5, {
      reason: 'r',
      acknowledged_codes: ['gate_outside'],
    });
    expect(post).toHaveBeenCalledWith('/events/signups/5/approve/', {
      reason: 'r',
      acknowledged_codes: ['gate_outside'],
    });
  });

  it('approve omits empty acknowledged_codes', async () => {
    await approveSignup(5, { acknowledged_codes: [] });
    expect(post).toHaveBeenCalledWith('/events/signups/5/approve/', undefined);
  });

  it('grant forwards acknowledged_codes', async () => {
    post.mockResolvedValue({ data: { seat, signup } });
    await grantRosterSeat(9, {
      signup_id: 5,
      reason: 'coach',
      acknowledged_codes: ['special_seat_role_mismatch'],
    });
    expect(post).toHaveBeenCalledWith('/events/roster-seats/9/grant/', {
      signup_id: 5,
      reason: 'coach',
      acknowledged_codes: ['special_seat_role_mismatch'],
    });
  });
});

describe('getStaffRosterSeats', () => {
  it('keeps capacity and general_capacity', async () => {
    get.mockResolvedValue({
      data: {
        rosters: [
          {
            id: 3,
            key: 'upper',
            name: 'Upper',
            capacity: 5,
            general_capacity: 4,
            open_seats: 0,
            seats: [],
            held: [],
          },
          {
            id: 4,
            key: 'lower',
            name: 'Lower',
            capacity: null,
            general_capacity: null,
            open_seats: null,
            seats: [],
            held: [],
          },
        ],
      },
    });
    const view = await getStaffRosterSeats(1);
    expect(get).toHaveBeenCalledWith('/events/1/rosters/');
    expect(view.rosters[0]).toMatchObject({ capacity: 5, general_capacity: 4 });
    expect(view.rosters[1]).toMatchObject({
      capacity: null,
      general_capacity: null,
    });
  });
});
