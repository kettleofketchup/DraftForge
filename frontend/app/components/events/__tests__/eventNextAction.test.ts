import { describe, expect, it } from 'vitest';
import { eventNextAction, stateAction } from '../eventNextAction';

describe('stateAction', () => {
  it.each([
    ['upcoming', { kind: 'open-signups', label: 'Open Signups' }],
    ['signups_open', { kind: 'start-rollcall', label: 'Start Roll Call' }],
    ['roll_call', { kind: 'open-rollcall', label: 'Open Roll Call' }],
    ['in_progress', null],
    ['completed', null],
    ['cancelled', null],
  ])('%s', (state, expected) => {
    expect(stateAction(state)).toEqual(expected);
  });
});

const openRollCall = {
  kind: 'open-rollcall',
  label: 'Open Roll Call',
  to: '/rollcall/7',
};
const complete = { kind: 'complete', label: 'Complete' };

describe('eventNextAction', () => {
  it.each([
    ['upcoming', false, null, { kind: 'open-signups', label: 'Open Signups' }],
    [
      'signups_open',
      false,
      null,
      { kind: 'start-rollcall', label: 'Start Roll Call' },
    ],
    ['roll_call', false, null, openRollCall],
    ['roll_call', true, 88, openRollCall],
    ['in_progress', true, null, complete],
    ['in_progress', true, 88, complete],
    [
      'in_progress',
      false,
      88,
      {
        kind: 'open-tournament',
        label: 'Open Tournament',
        to: '/tournament/88',
      },
    ],
    ['in_progress', false, null, null],
    ['completed', true, 88, null],
    ['cancelled', true, 88, null],
  ] as const)(
    '%s, may complete %s, tournament %s',
    (state, mayComplete, tournament, expected) => {
      expect(
        eventNextAction({
          id: 7,
          state,
          tournament,
          user_can_manage_event_staff: mayComplete,
        }),
      ).toEqual(expected);
    },
  );
});
