import { describe, expect, it } from 'vitest';
import {
  DraftCheckpointDetailSchema,
  DraftHistoryPageSchema,
  LiveDraftHistorySchema,
} from '../schemas';
import {
  checkpointLabel,
  pageCursorFor,
  personName,
  recordedPickOrder,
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
  page,
} from './fixtures';

const pin = (changes: Partial<DraftHistoryPin> = {}): DraftHistoryPin => ({
  tournamentId: 5,
  draftId: 9,
  runId: RUN_ID,
  pickNumber: 2,
  selection: { mode: 'pinned', checkpointId: cpId(2) },
  ...changes,
});

const pinned = (cp = checkpoint(2)) => {
  const context = resolveDisplayContext({
    pin: pin({ selection: { mode: 'pinned', checkpointId: cp.id } }),
    tournamentId: 5,
    draftId: 9,
    detail: DraftCheckpointDetailSchema.parse(detail(cp)),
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
