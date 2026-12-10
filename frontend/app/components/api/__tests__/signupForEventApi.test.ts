import { AxiosError, AxiosHeaders } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock('~/components/api/axios', () => ({ default: { post } }));

import { signupErrorSchema } from '~/components/events/schemas';

import { signupForEvent } from '../eventsAPI';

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
  friend_id_status: 'unconfirmed',
};

const userSteam = {
  steam_account_id: 123,
  steam_account_exists_checked: false,
  steam_account_not_found: false,
};

beforeEach(() => {
  post.mockReset();
});

describe('signupForEvent', () => {
  it('parses the notice and user_steam from the 201 body', async () => {
    post.mockResolvedValue({
      data: { ...signup, friend_id_notice: 'notice', user_steam: userSteam },
    });
    const result = await signupForEvent(1, { intent: 'rsvp' });
    expect(post).toHaveBeenCalledWith('/events/1/signup/', { intent: 'rsvp' });
    expect(result.friend_id_notice).toBe('notice');
    expect(result.user_steam).toEqual(userSteam);
    expect(result.friend_id_status).toBe('unconfirmed');
  });

  it('defaults the Friend ID keys when absent', async () => {
    post.mockResolvedValue({ data: signup });
    const result = await signupForEvent(1, { intent: 'rsvp' });
    expect(result.friend_id_notice).toBeNull();
    expect(result.user_steam).toBeNull();
  });

  it('rejects a malformed user_steam', async () => {
    post.mockResolvedValue({
      data: { ...signup, user_steam: { steam_account_id: 'x' } },
    });
    await expect(signupForEvent(1, { intent: 'rsvp' })).rejects.toBeInstanceOf(
      ZodError,
    );
  });

  it.each([
    [{ error: 'nope', reasons: [], code: 'steam_account_not_found' }],
    [{ unexpected: true }],
  ])('rethrows refusals unchanged (%o)', async (data) => {
    const err = new AxiosError(
      'fail',
      'ERR_BAD_REQUEST',
      undefined,
      undefined,
      {
        status: 400,
        statusText: '',
        data,
        headers: {},
        config: { headers: new AxiosHeaders() },
      },
    );
    post.mockRejectedValue(err);
    await expect(signupForEvent(1, { intent: 'rsvp' })).rejects.toBe(err);
  });
});

describe('signupErrorSchema', () => {
  it('accepts a refusal with code and field', () => {
    expect(
      signupErrorSchema.parse({
        error: 'nope',
        reasons: [],
        code: 'steam_account_not_found',
        field: 'steam_account_id',
      }),
    ).toMatchObject({ code: 'steam_account_not_found' });
  });

  it('accepts a legacy refusal without a code', () => {
    expect(signupErrorSchema.parse({ error: 'closed', reasons: [] })).toEqual({
      error: 'closed',
      reasons: [],
    });
  });
});
