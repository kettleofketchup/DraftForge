import { expect, it } from 'vitest';
import { eventDmOutcome } from '../eventDmOutcome';

const undelivered = {
  delivered: false,
  can_send: true,
  status: 'failed',
  error_code: null,
};

it.each([
  [50278, 'Member shares no Discord server with the bot'],
  [50007, 'Member does not accept DMs from the bot'],
  [10013, 'Discord account not found'],
  [null, 'Discord did not accept the message'],
])('reports a refused DM as failed (code %s)', (error_code, reason) => {
  expect(eventDmOutcome({ ...undelivered, error_code })).toEqual({
    state: 'failed',
    label: 'Failed',
    reason,
  });
});

it.each([
  ['delivered', { delivered: true, status: 'sent' }],
  ['unconfirmed', { status: 'unknown' }],
  ['pending', { status: 'pending' }],
  ['pending', { status: null }],
  ['pending', { status: undefined, error_code: undefined }],
  ['no_discord', { status: 'skipped_no_discord' }],
  ['no_discord', { status: null, can_send: false }],
  ['failed', { can_send: false }],
])('reports %s for %o', (state, fields) => {
  expect(eventDmOutcome({ ...undelivered, ...fields }).state).toBe(state);
});
