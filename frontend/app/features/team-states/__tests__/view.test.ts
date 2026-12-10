import { describe, expect, it } from 'vitest';
import type { TeamType } from '~/components/tournament/types';
import { pinnedReference } from '../schemas';
import {
  personLabel,
  pinnedTeamName,
  toDisplayTeam,
  toTeamDetailTarget,
} from '../view';
import { STATE_ID, pinnedState, stateWith } from './fixtures';

describe('toDisplayTeam', () => {
  it('carries the state identity without forging a team pk', () => {
    const team = toDisplayTeam(pinnedState);
    expect(team.viewMode).toBe('pinned');
    expect(team.stateId).toBe(STATE_ID);
    expect(team.teamIdentityId).toBe(1);
    expect(team.revision).toBe(7);
    expect(team).not.toHaveProperty('pk');
  });

  it('orders rated rows by frozen rating and agrees with the total', () => {
    const team = toDisplayTeam(pinnedState);
    expect(team.roster.map((p) => p.pk)).toEqual([2, 3, 4, 13]);
    expect(team.roster.map((p) => p.rating)).toEqual([4000, 3500, 3000, 2000]);
    expect(team.totalDraftMmr).toBe(12500);
    expect(team.roster.reduce((s, p) => s + (p.rating ?? 0), 0)).toBe(
      team.totalDraftMmr,
    );
    expect(team.averageDraftMmr).toBe(3125);
  });

  it('includes a captain who is not a member as a rated row', () => {
    const team = toDisplayTeam(
      stateWith({
        captain_id: 20,
        member_ids: [4],
        draft_mmr_by_user_id: { '20': 5000, '4': 3000 },
        total_draft_mmr: 8000,
      }),
    );
    expect(team.roster.map((p) => p.pk)).toEqual([20, 4]);
    expect(team.captain?.pk).toBe(20);
  });

  it('marks leadership and unrated stand-ins and dropouts', () => {
    const team = toDisplayTeam(pinnedState);
    expect(team.captain?.pk).toBe(2);
    expect(team.deputy?.pk).toBe(3);
    expect(team.dropins.map((p) => [p.pk, p.rating])).toEqual([[12, null]]);
    expect(team.lefts.map((p) => [p.pk, p.rating])).toEqual([[5, null]]);
  });

  it('keeps a deleted person in their slot with their frozen rating', () => {
    const team = toDisplayTeam(pinnedState);
    const missing = team.roster.find((p) => p.pk === 13)!;
    expect(missing.available).toBe(false);
    expect(missing.rating).toBe(2000);
    expect(personLabel(missing)).toBe('Player #13');
  });

  it('treats a person absent from the people map as unavailable', () => {
    const { ['4']: _gone, ...people } = pinnedState.people;
    const team = toDisplayTeam({ ...pinnedState, people });
    expect(personLabel(team.roster.find((p) => p.pk === 4)!)).toBe('Player #4');
  });

  it('renders the current name of an available person', () => {
    const team = toDisplayTeam(pinnedState);
    expect(personLabel(team.roster.find((p) => p.pk === 4)!)).toBe(
      'Member Four',
    );
  });

  it('withholds ratings when the state has no rating organization', () => {
    const team = toDisplayTeam(
      stateWith({
        rating_context: {
          organization_id: null,
          game_type: 1,
          league_id: null,
        },
        draft_mmr_by_user_id: { '2': 0, '3': 0, '4': 0, '13': 0 },
        total_draft_mmr: 0,
      }),
    );
    expect(team.roster.every((p) => p.rating === null)).toBe(true);
    expect(team.totalDraftMmr).toBeNull();
    expect(team.averageDraftMmr).toBeNull();
  });

  it('uses the recorded name, falling back to the recorded captain', () => {
    expect(pinnedTeamName(toDisplayTeam(pinnedState))).toBe('Team North');
    expect(pinnedTeamName(toDisplayTeam(stateWith({ name: '' })))).toBe(
      "north_captain's Team",
    );
  });
});

describe('toTeamDetailTarget', () => {
  it('wraps a live team and passes a pinned reference through', () => {
    const live = { pk: 1, name: 'Live' } as unknown as TeamType;
    expect(toTeamDetailTarget(live)).toEqual({ mode: 'live', team: live });
    const ref = pinnedReference(pinnedState);
    expect(ref).toEqual({
      mode: 'pinned',
      stateId: STATE_ID,
      state: pinnedState,
    });
    expect(toTeamDetailTarget(ref)).toBe(ref);
  });
});
