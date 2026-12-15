import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { describe, expect, it } from 'vitest';
import { friendIdErrorMessage } from '../errors';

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

describe('friendIdErrorMessage', () => {
  it.each([
    [
      409,
      {
        code: 'steam_account_id_taken',
        error: 'Friend ID 5 is already assigned to Bob.',
      },
    ],
    [400, { code: 'steam_account_not_found', error: 'No Steam account.' }],
    [400, { code: 'invalid_friend_id', error: 'Digits only.' }],
    [400, { code: 'friend_id_already_set', error: 'Already set to 9.' }],
    [
      429,
      { code: 'steam_lookup_rate_limited', error: 'Try again in an hour.' },
    ],
    [
      403,
      { code: 'steam_account_verified_elsewhere', error: 'Verified by Org.' },
    ],
  ])('reads the staff endpoint %i %o', (status, body) => {
    expect(friendIdErrorMessage(httpError(status, body))).toBe(body.error);
  });

  it('reads the member endpoint field-keyed message', () => {
    expect(
      friendIdErrorMessage(
        httpError(400, {
          code: 'duplicate_friend_id',
          steam_account_id: 'Friend ID 5 is already registered.',
        }),
      ),
    ).toBe('Friend ID 5 is already registered.');
  });

  it('ignores unrelated errors', () => {
    expect(
      friendIdErrorMessage(httpError(400, { code: 'other', error: 'Bad' })),
    ).toBeNull();
    expect(friendIdErrorMessage(httpError(403, { detail: 'No.' }))).toBeNull();
    expect(friendIdErrorMessage(new Error('offline'))).toBeNull();
  });
});
