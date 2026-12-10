import { describe, expect, it } from 'vitest';
import { BracketMatchSchema } from '~/components/bracket/schemas';
import { HeroDraftSchema } from '~/components/herodraft/schemas';
import { mapApiMatchToMatch } from '~/store/bracketStore';
import {
  GameLineupSummarySchema,
  LineupHistoryPageSchema,
  LineupRevisionDetailSchema,
  LineupRevisionSchema,
} from '../schemas';
import {
  bracketSideDisplay,
  displayWinner,
  lineupStatus,
  resolveLineupView,
  withoutLineupRevision,
} from '../selection';
import {
  GAME,
  bracketMatch,
  historyPage,
  liveNorth,
  revId,
  revision,
  revisionDetail,
  summary,
} from './fixtures';

describe('lineup schemas', () => {
  it('parses public revisions without actor or reason', () => {
    const parsed = LineupRevisionSchema.parse(revision(1));
    expect(parsed).not.toHaveProperty('actor_id');
    expect(parsed).not.toHaveProperty('reason');
  });

  it('keeps staff actor and reason when the server sends them', () => {
    const parsed = LineupRevisionSchema.parse(
      revision(2, { actor_id: 4, reason: 'Wrong side recorded' }),
    );
    expect(parsed.reason).toBe('Wrong side recorded');
    expect(parsed.actor_id).toBe(4);
  });

  it('parses history pages and revision details with shared states', () => {
    const page = LineupHistoryPageSchema.parse(
      historyPage([revision(2), revision(1)], { next_cursor: 'NDE6MQ' }),
    );
    expect(page.revisions.map((r) => r.version)).toEqual([2, 1]);
    expect(page.next_cursor).toBe('NDE6MQ');
    const detail = LineupRevisionDetailSchema.parse(revisionDetail(1));
    expect(detail.revision.id).toBe(revId(1));
  });

  it('rejects an unknown lineup status', () => {
    expect(() =>
      GameLineupSummarySchema.parse(summary({ status: 'mystery' })),
    ).toThrow();
  });

  it('keeps lineup and live team ids on bracket matches', () => {
    const api = BracketMatchSchema.parse({
      pk: GAME,
      round: 1,
      position: 0,
      bracket_type: 'winners',
      radiant_team: liveNorth,
      dire_team: null,
      winning_team: null,
      status: 'pending',
      gameid: null,
      lineup: summary(),
      live_team_ids: { radiant: 1, dire: null, winning: null },
    });
    const match = mapApiMatchToMatch(api, [api]);
    expect(match.lineup?.version).toBe(2);
    expect(match.liveTeamIds).toEqual({
      radiant: 1,
      dire: null,
      winning: null,
    });
  });

  it('keeps hero draft pinned fields', () => {
    const team = {
      id: 1,
      tournament_team: 1,
      captain: null,
      team_name: 'North at lock',
      members: [],
      is_first_pick: null,
      is_radiant: true,
      reserve_time_remaining: 0,
      is_ready: false,
      is_connected: false,
      team_state_id: revId(1),
      pinned_captain_id: 2,
      pinned_member_ids: [2],
    };
    const parsed = HeroDraftSchema.parse({
      id: 1,
      game: GAME,
      state: 'completed',
      roll_winner: null,
      draft_teams: [team],
      rounds: [],
      current_round: null,
      created_at: 'x',
      updated_at: 'x',
      lineup: summary(),
    });
    expect(parsed.draft_teams[0].pinned_captain_id).toBe(2);
    expect(parsed.lineup?.status).toBe('locked');
  });
});

describe('lineupStatus', () => {
  it('labels preview, awaiting, bye, unknown and locked distinctly', () => {
    const labels = [
      lineupStatus(summary({ status: 'live_preview', available: false }), true),
      lineupStatus(
        summary({ status: 'live_preview', available: false }),
        false,
      ),
      lineupStatus(summary({ status: 'no_complete_lineup' }), false),
      lineupStatus(summary({ status: 'unknown_pre_rollout' }), true),
      lineupStatus(summary(), true),
    ];
    expect(new Set(labels.map((l) => l.key)).size).toBe(5);
    expect(new Set(labels.map((l) => l.label)).size).toBe(5);
    expect(labels[4].label).toContain('v2');
  });
});

describe('bracketSideDisplay', () => {
  it('shows the recorded side for the same team identity', () => {
    const side = bracketSideDisplay(bracketMatch(), 'radiant');
    expect(side.mode).toBe('pinned');
    if (side.mode !== 'pinned') return;
    expect(side.side.name).toBe('North corrected');
    // live captain changed after the lock; never borrow today's captain
    expect(side.captain).toBeNull();
  });

  it('borrows current person rendering when the recorded captain is unchanged', () => {
    const side = bracketSideDisplay(bracketMatch(), 'dire');
    expect(side.mode === 'pinned' && side.captain?.pk).toBe(6);
  });

  it('shows the live team while an unsaved edit moved a different team in', () => {
    const other = { ...liveNorth, pk: 77 };
    const side = bracketSideDisplay(
      bracketMatch({ radiantTeam: other }),
      'radiant',
    );
    expect(side).toEqual({ mode: 'live', team: other });
  });

  it('keeps the recorded side when its live team was deleted', () => {
    const side = bracketSideDisplay(
      bracketMatch({ radiantTeam: undefined }),
      'radiant',
    );
    expect(side.mode).toBe('pinned');
  });

  it('uses live teams for unpinned games', () => {
    const match = bracketMatch({
      lineup: summary({
        status: 'live_preview',
        available: false,
        radiant: null,
        dire: null,
      }) as never,
    });
    expect(bracketSideDisplay(match, 'radiant')).toEqual({
      mode: 'live',
      team: liveNorth,
    });
  });

  it('shows the recorded winner when the live winner cannot be derived', () => {
    const match = bracketMatch({
      status: 'completed',
      winner: undefined,
      lineup: summary({ winner_side: 'dire' }) as never,
    });
    expect(displayWinner(match)).toBe('dire');
    expect(displayWinner({ ...match, winner: 'radiant' })).toBe('radiant');
  });
});

describe('resolveLineupView', () => {
  const base = {
    gameId: GAME,
    summary: GameLineupSummarySchema.parse(summary()),
    winningTeamId: null,
  };

  it('resolves an explicitly selected older version, not the active one', () => {
    const detail = LineupRevisionDetailSchema.parse(revisionDetail(1));
    const view = resolveLineupView({
      ...base,
      selectedRevisionId: revId(1),
      detail,
      isLoading: false,
    });
    expect(view.mode).toBe('pinned');
    if (view.mode !== 'pinned') return;
    expect(view.isActive).toBe(false);
    expect(view.radiant?.payload.name).toBe('North at lock');
  });

  it('never falls back to the current lineup for an unreadable selection', () => {
    expect(
      resolveLineupView({
        ...base,
        selectedRevisionId: revId(1),
        detail: null,
        isLoading: false,
      }).mode,
    ).toBe('unavailable');
    expect(
      resolveLineupView({
        ...base,
        selectedRevisionId: revId(1),
        detail: undefined,
        isLoading: true,
      }).mode,
    ).toBe('loading');
  });

  it('ignores a late response for another revision', () => {
    const detail = LineupRevisionDetailSchema.parse(revisionDetail(2));
    expect(
      resolveLineupView({
        ...base,
        selectedRevisionId: revId(1),
        detail,
        isLoading: false,
      }).mode,
    ).toBe('loading');
  });

  it('marks a locked lineup that is not public as unavailable', () => {
    expect(
      resolveLineupView({
        ...base,
        summary: GameLineupSummarySchema.parse(
          summary({ available: false, active_revision_id: null }),
        ),
        selectedRevisionId: null,
        detail: undefined,
        isLoading: false,
      }).mode,
    ).toBe('unavailable');
  });

  it('stays live for previews', () => {
    expect(
      resolveLineupView({
        ...base,
        summary: GameLineupSummarySchema.parse(
          summary({
            status: 'live_preview',
            available: false,
            active_revision_id: null,
          }),
        ),
        selectedRevisionId: null,
        detail: undefined,
        isLoading: false,
      }).mode,
    ).toBe('live');
  });

  it('drops the revision parameter from carried search params', () => {
    const params = new URLSearchParams('tab=bracket&lineup_revision=abc');
    expect(withoutLineupRevision(params)).toBe('?tab=bracket');
    expect(
      withoutLineupRevision(new URLSearchParams('lineup_revision=a')),
    ).toBe('');
  });
});
