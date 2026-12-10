import { describe, expect, it } from 'vitest';
import {
  DraftCheckpointDetailSchema,
  DraftHistoryPageSchema,
  LiveDraftHistorySchema,
  type DetailCheckpoint,
  type DraftCheckpoint,
} from '../schemas';
import {
  checkpointLabel,
  firstRecordedCheckpoint,
  pageCursorFor,
  personName,
  recordedPickLog,
  recordedPickOrder,
  recordedPool,
  recordedShuffleOrder,
  resolveDisplayContext,
  selectDraftTeams,
  selectionForRound,
  supersededIds,
  unreadableTeamIds,
  type DraftHistoryPin,
} from '../selection';
import {
  NORTH_STATE,
  OLD_RUN_ID,
  RUN_ID,
  SOUTH_STATE,
  checkpoint,
  cpId,
  detail,
  legacyCheckpoint,
  page,
  pageCheckpoint,
  people,
  recordedPool as recordedPoolFixture,
  states,
} from './fixtures';

const pin = (changes: Partial<DraftHistoryPin> = {}): DraftHistoryPin => ({
  tournamentId: 5,
  draftId: 9,
  runId: RUN_ID,
  pickNumber: 2,
  selection: { mode: 'pinned', checkpointId: cpId(2) },
  ...changes,
});

const isDetail = (cp: DraftCheckpoint): cp is DetailCheckpoint =>
  cp.available_pool.status !== 'recorded_summary';

const pinned = (cp: DraftCheckpoint = checkpoint(2)) => {
  const context = resolveDisplayContext({
    pin: pin({ selection: { mode: 'pinned', checkpointId: cp.id } }),
    tournamentId: 5,
    draftId: 9,
    detail: isDetail(cp)
      ? DraftCheckpointDetailSchema.parse(detail(cp))
      : { ...detail(checkpoint(cp.sequence)), checkpoint: cp },
  });
  if (context.mode !== 'pinned') throw new Error(context.mode);
  return context;
};

describe('draft history schemas', () => {
  it('parses a history page and checkpoint detail', () => {
    expect(() =>
      DraftHistoryPageSchema.parse(page([checkpoint(1), checkpoint(2)])),
    ).not.toThrow();
    expect(
      DraftCheckpointDetailSchema.parse(detail(checkpoint(2))).checkpoint
        .team_states,
    ).toEqual({ '1': NORTH_STATE, '2': SOUTH_STATE });
  });

  it('keeps pool players off pages and summaries off details', () => {
    const cp = checkpoint(2);
    const parsedPage = DraftHistoryPageSchema.parse(page([cp]));
    expect(parsedPage.checkpoints[0].available_pool).toEqual({
      status: 'recorded_summary',
      basis: 'before_pick',
      size: 2,
    });
    expect(
      DraftCheckpointDetailSchema.parse(detail(cp)).checkpoint.available_pool,
    ).toMatchObject({
      status: 'recorded',
      players: [{ user_id: 21 }, { user_id: 30 }],
    });
    expect(() =>
      DraftHistoryPageSchema.parse({ ...page([]), checkpoints: [cp] }),
    ).toThrow();
    expect(() =>
      DraftCheckpointDetailSchema.parse({
        ...detail(cp),
        checkpoint: pageCheckpoint(cp),
      }),
    ).toThrow();
  });

  it('parses legacy checkpoints as not recorded on both endpoints', () => {
    const legacy = legacyCheckpoint(2);
    expect(
      DraftHistoryPageSchema.parse(page([legacy])).checkpoints[0],
    ).toMatchObject({
      schema_version: 1,
      available_pool: { status: 'not_recorded' },
    });
    expect(
      DraftCheckpointDetailSchema.parse(detail(legacy)).checkpoint,
    ).toMatchObject({
      schema_version: 1,
      available_pool: { status: 'not_recorded' },
    });
  });

  it('accepts null or uuid committed checkpoint links on round facts', () => {
    const rounds = DraftCheckpointDetailSchema.parse(detail(checkpoint(2)))
      .checkpoint.rounds;
    expect(rounds.map((r) => r.committed_checkpoint_id)).toEqual([
      cpId(1),
      cpId(2),
      null,
      null,
    ]);
    const bad = checkpoint(2);
    bad.rounds[0] = { ...bad.rounds[0], committed_checkpoint_id: 'nope' };
    expect(() => DraftCheckpointDetailSchema.parse(detail(bad))).toThrow();
  });

  it('keeps unrelated live draft fields while validating history fields', () => {
    const live = {
      pk: 9,
      users_remaining: [{ pk: 1, extra: 'kept' }],
      history: { active_run_id: RUN_ID, latest_sequence: 4 },
      draft_rounds: [
        {
          pk: 1,
          captain: { pk: 2, extra: true },
          committed_checkpoint_id: cpId(2),
          history_availability: 'captured',
        },
      ],
    };
    expect(LiveDraftHistorySchema.parse(live)).toEqual(live);
    expect(() =>
      LiveDraftHistorySchema.parse({
        ...live,
        draft_rounds: [{ pk: 1, history_availability: 'today' }],
      }),
    ).toThrow();
  });
});

describe('resolveDisplayContext', () => {
  it('pins every team at the checkpoint in recorded draft order', () => {
    const refs = selectDraftTeams(pinned());
    expect(refs.map((r) => r.mode === 'pinned' && r.stateId)).toEqual([
      NORTH_STATE,
      SOUTH_STATE,
    ]);
  });

  it('stays live for another tournament or draft, so a late selection cannot leak', () => {
    for (const ids of [
      { tournamentId: 6, draftId: 9 },
      { tournamentId: 5, draftId: 10 },
    ]) {
      expect(
        resolveDisplayContext({
          pin: pin(),
          ...ids,
          detail: detail(checkpoint(2)),
        }),
      ).toEqual({ mode: 'live', tournamentId: ids.tournamentId });
    }
  });

  it('refuses a response for another checkpoint or run', () => {
    const other = resolveDisplayContext({
      pin: pin(),
      tournamentId: 5,
      draftId: 9,
      detail: detail(checkpoint(3)),
    });
    expect(other).toMatchObject({
      mode: 'unavailable',
      reason: 'not_readable',
    });
    const foreignRun = resolveDisplayContext({
      pin: pin(),
      tournamentId: 5,
      draftId: 9,
      detail: detail(checkpoint(2, { run_id: OLD_RUN_ID })),
    });
    expect(foreignRun).toMatchObject({ mode: 'unavailable' });
  });

  it('waits while loading and never falls back to live teams', () => {
    expect(
      resolveDisplayContext({
        pin: pin(),
        tournamentId: 5,
        draftId: 9,
        detail: undefined,
      }),
    ).toEqual({ mode: 'loading' });
    expect(
      selectDraftTeams({ mode: 'loading' }, [{ pk: 1 }, { pk: 2 }]),
    ).toEqual([]);
  });

  it('keeps an unknown prior round explicitly unavailable', () => {
    const context = resolveDisplayContext({
      pin: pin({
        selection: { mode: 'unavailable', reason: 'unavailable_pre_capture' },
      }),
      tournamentId: 5,
      draftId: 9,
      detail: undefined,
    });
    expect(context).toEqual({
      mode: 'unavailable',
      reason: 'unavailable_pre_capture',
      pickNumber: 2,
    });
    expect(selectDraftTeams(context, [{ pk: 1 }])).toEqual([]);
  });

  it('lists unreadable team states without inventing a roster', () => {
    const cp = checkpoint(2, {
      team_states: { '1': NORTH_STATE, '2': null },
    });
    const context = pinned(cp);
    expect(selectDraftTeams(context)).toHaveLength(1);
    expect(unreadableTeamIds(cp)).toEqual([2]);
  });

  it('returns live team references in live mode', () => {
    expect(
      selectDraftTeams({ mode: 'live', tournamentId: 5 }, [
        { pk: 1 },
        { pk: null },
      ]),
    ).toEqual([{ mode: 'live', teamId: 1 }]);
  });
});

describe('selectionForRound', () => {
  const latest = 104;
  it('pins a past committed round to its checkpoint', () => {
    expect(
      selectionForRound(
        {
          pk: 102,
          committed_checkpoint_id: cpId(2),
          history_availability: 'captured',
        },
        latest,
      ),
    ).toEqual({ mode: 'pinned', checkpointId: cpId(2) });
  });
  it('marks a pre-capture round unavailable', () => {
    expect(
      selectionForRound(
        { pk: 101, history_availability: 'unavailable_pre_capture' },
        latest,
      ),
    ).toEqual({ mode: 'unavailable', reason: 'unavailable_pre_capture' });
  });
  it('keeps the latest and unpicked rounds live', () => {
    expect(selectionForRound({ pk: 104 }, latest)).toEqual({ mode: 'live' });
    expect(
      selectionForRound(
        { pk: 103, history_availability: 'not_picked' },
        latest,
      ),
    ).toEqual({ mode: 'live' });
  });
});

describe('checkpoint navigation labels', () => {
  it('lists an undone pick and its re-pick as distinct attempts', () => {
    const first = checkpoint(2);
    const undone = checkpoint(3, {
      kind: 'pick_undone',
      superseded_checkpoint_id: first.id,
      choice_id: null,
    });
    const repick = checkpoint(4, {
      choice_id: 30,
      superseded_checkpoint_id: first.id,
    });
    const superseded = supersededIds([first, undone, repick]);
    expect(
      [first, undone, repick].map((c) => checkpointLabel(c, superseded)),
    ).toEqual([
      'Pick 2 — after pick · superseded',
      'Pick 2 — undone',
      'Pick 2 — after pick (re-pick)',
    ]);
  });

  it('computes the page that holds a sequence', () => {
    expect(pageCursorFor(1)).toBe(0);
    expect(pageCursorFor(25)).toBe(0);
    expect(pageCursorFor(26)).toBe(25);
  });
});

describe('recorded order', () => {
  it('uses recorded round facts and the original picker, not today', () => {
    const context = pinned();
    const order = recordedPickOrder(context.checkpoint, context.states, 8);
    expect(order.map((p) => [p.round.pick_number, p.isThisPick])).toEqual([
      [2, true],
      [3, false],
      [4, false],
    ]);
    expect(order[0].round.captain_id).toBe(20);
    expect(personName(context.people, context.checkpoint.picker_id)).toBe(
      'south_captain',
    );
    expect(order[0].team?.stateId).toBe(SOUTH_STATE);
  });

  it('orders shuffle teams by frozen totals', () => {
    const statuses = recordedShuffleOrder(pinned());
    expect(
      statuses.map((s) => [s.team.stateId, s.pickOrder, s.isPicking]),
    ).toEqual([
      [SOUTH_STATE, 1, true],
      [NORTH_STATE, 2, false],
    ]);
    expect(statuses[1].totalMmr).toBe(12500);
  });
});

describe('recordedPool', () => {
  it('sorts by recorded rating then name and marks the picked player', () => {
    const view = recordedPool(
      pinned(
        checkpoint(2, {
          available_pool: recordedPoolFixture('before_pick', [
            { user_id: 2, draft_mmr: 1800 },
            { user_id: 21, draft_mmr: 2500 },
            { user_id: 30, draft_mmr: 1800 },
          ]),
        }),
      ),
    );
    if (view.status !== 'recorded') throw new Error(view.status);
    expect(view.basis).toBe('before_pick');
    expect(view.organizationId).toBe(1);
    expect(view.leagueId).toBe(1);
    expect(
      view.rows.map((r) => [r.userId, r.draftMmr, r.rating, r.picked]),
    ).toEqual([
      [21, 2500, '2,500', true],
      [30, 1800, '1,800', false],
      [2, 1800, '1,800', false],
    ]);
    expect(view.rows[0].name).toBe('south_member');
    expect(view.rows.every((r) => r.available)).toBe(true);
  });

  it('shows N/A when the draft had no league', () => {
    const view = recordedPool(
      pinned(
        checkpoint(2, {
          available_pool: {
            ...recordedPoolFixture(),
            rating_context: {
              organization_id: null,
              league_id: null,
              game_type: 1,
            },
            players: [
              { user_id: 21, draft_mmr: 0 },
              { user_id: 30, draft_mmr: 0 },
            ],
          },
        }),
      ),
    );
    if (view.status !== 'recorded') throw new Error(view.status);
    expect(view.organizationId).toBeNull();
    expect(view.rows.map((r) => [r.name, r.rating])).toEqual([
      ['free_agent', 'N/A'],
      ['south_member', 'N/A'],
    ]);
  });

  it('names a missing or deleted player by pk', () => {
    const view = recordedPool(
      pinned(
        checkpoint(2, {
          available_pool: recordedPoolFixture('before_pick', [
            { user_id: 21, draft_mmr: 2500 },
            { user_id: 99, draft_mmr: 100 },
          ]),
        }),
      ),
    );
    if (view.status !== 'recorded') throw new Error(view.status);
    expect(view.rows[1]).toMatchObject({
      userId: 99,
      name: 'Player #99',
      available: false,
    });
  });

  it('is loading while only the page summary is cached', () => {
    expect(recordedPool(pinned(pageCheckpoint(checkpoint(2))))).toEqual({
      status: 'loading',
    });
  });

  it('passes through a pool that was not recorded', () => {
    expect(recordedPool(pinned(legacyCheckpoint(2)))).toEqual({
      status: 'not_recorded',
    });
  });
});

describe('recordedPickLog', () => {
  const context = pinned();

  it('lists made picks in order with the recorded team and captain', () => {
    const rows = recordedPickLog(
      context.checkpoint,
      states,
      people as typeof context.people,
    );
    expect(rows).toEqual([
      {
        pickNumber: 1,
        phase: 1,
        teamId: 1,
        teamName: 'Team North',
        captainId: 2,
        choiceId: 13,
        wasTie: false,
        checkpointId: cpId(1),
        current: false,
      },
      {
        pickNumber: 2,
        phase: 1,
        teamId: 2,
        teamName: 'Team South',
        captainId: 20,
        choiceId: 21,
        wasTie: false,
        checkpointId: cpId(2),
        current: true,
      },
    ]);
  });

  it('links only the live choice after undo and re-pick', () => {
    const base = checkpoint(4);
    const repick = checkpoint(4, {
      choice_id: 30,
      superseded_checkpoint_id: cpId(2),
      rounds: base.rounds.map((r) =>
        r.round_id === 102
          ? { ...r, choice_id: 30, committed_checkpoint_id: cpId(4) }
          : r,
      ),
    });
    const undone = checkpoint(3, {
      kind: 'pick_undone',
      choice_id: null,
      rounds: base.rounds.map((r) =>
        r.round_id === 102
          ? {
              ...r,
              choice_id: null,
              committed_checkpoint_id: null,
              history_availability: 'not_picked' as const,
            }
          : r,
      ),
    });
    const picks = (cp: DraftCheckpoint) =>
      recordedPickLog(cp, states, people as typeof context.people).map((r) => [
        r.pickNumber,
        r.choiceId,
        r.checkpointId,
      ]);
    expect(picks(repick)).toEqual([
      [1, 13, cpId(1)],
      [2, 30, cpId(4)],
    ]);
    expect(picks(undone)).toEqual([[1, 13, cpId(1)]]);
  });

  it('keeps pre-capture picks with their captain and player but no link', () => {
    const cp = checkpoint(2, {
      rounds: checkpoint(2).rounds.map((r) =>
        r.round_id === 101
          ? {
              ...r,
              committed_checkpoint_id: null,
              history_availability: 'unavailable_pre_capture' as const,
            }
          : r,
      ),
    });
    expect(
      recordedPickLog(cp, states, people as typeof context.people)[0],
    ).toMatchObject({
      captainId: 2,
      choiceId: 13,
      checkpointId: null,
    });
  });

  it('falls back to Team #id without a readable state', () => {
    const cp = checkpoint(2, { team_states: { '1': NORTH_STATE, '2': null } });
    expect(
      recordedPickLog(cp, states, people as typeof context.people).map(
        (r) => r.teamName,
      ),
    ).toEqual(['Team North', 'Team #2']);
  });
});

describe('firstRecordedCheckpoint', () => {
  const started = pageCheckpoint(
    checkpoint(1, { kind: 'initialized', pick_number: null }),
  );
  const firstPick = pageCheckpoint(checkpoint(2));
  const undo = pageCheckpoint(checkpoint(3, { kind: 'pick_undone' }));
  const laterPick = pageCheckpoint(checkpoint(4));

  it('picks the earliest committed pick regardless of page order', () => {
    expect(
      firstRecordedCheckpoint([laterPick, undo, firstPick, started])?.id,
    ).toBe(firstPick.id);
  });

  it('falls back to the initialized checkpoint when no pick is recorded', () => {
    const rebuilt = pageCheckpoint(
      checkpoint(2, { kind: 'roster_rebuilt', pick_number: null }),
    );
    expect(firstRecordedCheckpoint([rebuilt, started])?.id).toBe(started.id);
  });

  it('is undefined without checkpoints', () => {
    expect(firstRecordedCheckpoint([])).toBeUndefined();
  });
});
