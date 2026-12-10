import { describe, expect, it } from 'vitest';
import { displayCaptain, displayMembers, draftTeamLabel } from '../pinnedTeam';
import type { DraftTeam } from '../types';

const person = (pk: number, username: string) => ({
  pk,
  username,
  nickname: null,
  avatar: null,
});

function team(overrides: Partial<DraftTeam> = {}): DraftTeam {
  return {
    id: 1,
    tournament_team: 1,
    captain: person(9, 'captain_today'),
    team_name: 'North at lock',
    members: [person(2, 'captain_at_lock'), person(4, 'member')],
    is_first_pick: null,
    is_radiant: true,
    reserve_time_remaining: 0,
    is_ready: false,
    is_connected: false,
    ...overrides,
  };
}

describe('hero draft pinned display', () => {
  it('uses the live captain for an unpinned side', () => {
    expect(displayCaptain(team())?.pk).toBe(9);
  });

  it('shows the recorded captain, not today’s, for a pinned side', () => {
    const pinned = team({
      team_state_id: '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2c01',
      pinned_captain_id: 2,
      members: [person(4, 'member')],
      pinned_members: [person(2, 'captain_at_lock'), person(4, 'member')],
    });
    expect(displayCaptain(pinned)?.pk).toBe(2);
    expect(draftTeamLabel(pinned)).toBe('captain_at_lock');
    expect(displayMembers(pinned).map((m) => m.pk)).toEqual([2, 4]);
  });

  it('falls back to the recorded team name when the captain is not hydrated', () => {
    const pinned = team({
      team_state_id: '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2c01',
      pinned_captain_id: 77,
    });
    expect(displayCaptain(pinned)).toBeNull();
    expect(draftTeamLabel(pinned)).toBe('North at lock');
  });
});
