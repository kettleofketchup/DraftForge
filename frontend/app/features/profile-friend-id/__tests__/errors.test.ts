import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { describe, expect, it } from 'vitest';

import { profileFriendIdError } from '../errors';

function httpError(status: number, data: unknown): AxiosError {
  const response = {
    status,
    data,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
  } as AxiosResponse;
  return new AxiosError(
    'failed',
    String(status),
    undefined,
    undefined,
    response,
  );
}

describe('profileFriendIdError', () => {
  it.each([
    [
      400,
      'steam_account_not_found',
      'No Steam account has Friend ID 123. Check the number on your Dota 2 profile or Steam friends page.',
    ],
    [400, 'invalid_friend_id', 'Friend ID must be a number.'],
    [
      403,
      'steam_account_verified_elsewhere',
      'Friend ID 123 was verified by site staff. Only site staff can change or clear it.',
    ],
    [
      429,
      'steam_lookup_rate_limited',
      'Too many Friend ID checks. Try again in an hour.',
    ],
    [
      503,
      'steam_unreachable_recheck',
      "Steam couldn't be reached to re-check Friend ID 123. Try again in a few minutes or enter a different number.",
    ],
  ])('maps a %i %s to its message', (status, code, message) => {
    expect(
      profileFriendIdError(httpError(status, { error: message, code })),
    ).toBe(message);
  });

  it('maps the 409 duplicate body', () => {
    expect(
      profileFriendIdError(
        httpError(409, {
          error: 'This Friend ID is already linked to another account',
        }),
      ),
    ).toBe('This Friend ID is already linked to another account');
  });

  it('ignores other codes', () => {
    expect(
      profileFriendIdError(httpError(400, { error: 'Bad', code: 'other' })),
    ).toBeNull();
  });

  it('ignores errors without a response', () => {
    expect(profileFriendIdError(new Error('offline'))).toBeNull();
    expect(profileFriendIdError(undefined)).toBeNull();
  });
});
