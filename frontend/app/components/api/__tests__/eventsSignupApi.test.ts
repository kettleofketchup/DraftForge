import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
const logged = vi.hoisted(() => ({ error: vi.fn() }));

vi.mock('~/components/api/axios', () => ({ default: { post } }));
vi.mock('~/lib/logger', () => ({
  getLogger: () => ({ error: logged.error, warn: vi.fn(), info: vi.fn() }),
}));

import { extractApiError } from '~/lib/apiError';
import { SignupAdmissionError, signupForEvent } from '../eventsAPI';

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
  status: 'pending_approval',
  waitlist_position: null,
  created_at: '2026-11-25T00:00:00Z',
  updated_at: '2026-11-25T00:00:00Z',
  eligibility_reasons: [
    {
      code: 'mmr_unverified',
      severity: 'needs_approval',
      rule: 'require-mmr-verified',
      message: 'This event requires staff-verified MMR.',
      fix: { kind: 'contact_host', url: '/user/3' },
      params: {},
    },
  ],
};

const ticket = {
  kind: 'open_ticket',
  url: 'https://discord.com/channels/876543210987654321/123456789012345678',
  label: 'Rank help',
  channel_id: '123456789012345678',
  user_id: null,
  discord_user_id: null,
  available_at: null,
};

const refusal = {
  error: 'This event requires staff-verified MMR.',
  reasons: [
    {
      code: 'mmr_unverified',
      severity: 'block',
      rule: 'require-mmr-verified',
      message: 'This event requires staff-verified MMR.',
      fix: ticket,
      fixes: [ticket, { kind: 'teleport', url: null }],
      params: { min_mmr: 3000 },
    },
  ],
};

function rejected(status: number, data: unknown): AxiosError {
  return new AxiosError('x', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    data,
    headers: {},
    statusText: '',
    config: { headers: new AxiosHeaders() },
  } as AxiosResponse);
}

beforeEach(() => {
  post.mockReset();
  logged.error.mockReset();
});

describe('signupForEvent', () => {
  it('parses the created signup and normalizes legacy reasons', async () => {
    post.mockResolvedValue({ data: signup });
    const result = await signupForEvent(1, { intent: 'rsvp' });
    expect(post).toHaveBeenCalledWith('/events/1/signup/', { intent: 'rsvp' });
    const [reason] = result.eligibility_reasons ?? [];
    expect(reason.fixes).toEqual([
      {
        kind: 'contact_host',
        url: '/user/3',
        label: null,
        channel_id: null,
        user_id: null,
        discord_user_id: null,
        available_at: null,
      },
    ]);
    expect(reason.fix).toEqual(reason.fixes[0]);
  });

  it('rejects a malformed success body as a logged contract error', async () => {
    post.mockResolvedValue({ data: { id: 'nope' } });
    await expect(signupForEvent(1, { intent: 'rsvp' })).rejects.toBeInstanceOf(
      ZodError,
    );
    expect(logged.error).toHaveBeenCalled();
  });

  it('throws a typed admission error carrying every reason and fix', async () => {
    post.mockRejectedValue(rejected(400, refusal));
    const err = await signupForEvent(1, { intent: 'rsvp' }).catch((e) => e);
    expect(err).toBeInstanceOf(SignupAdmissionError);
    expect(err.message).toBe(refusal.error);
    expect(err.reasons).toHaveLength(1);
    expect(err.reasons[0].fixes.map((f: { kind: string }) => f.kind)).toEqual([
      'open_ticket',
      'teleport',
    ]);
    expect(err.reasons[0].fixes[1].label).toBeNull();
    expect(err.reasons[0].fix).toEqual(err.reasons[0].fixes[0]);
    expect(err.reasons[0].params).toEqual({ min_mmr: 3000 });
    expect(extractApiError(err)).toBe(refusal.error);
  });

  it('keeps the primary fix coherent with fixes', async () => {
    const reason = { ...refusal.reasons[0], fix: null, fixes: [ticket] };
    post.mockRejectedValue(rejected(400, { ...refusal, reasons: [reason] }));
    const err = await signupForEvent(1, { intent: 'rsvp' }).catch((e) => e);
    expect(err.reasons[0].fix).toEqual(ticket);
  });

  it('accepts a reason without any fix', async () => {
    const reason = { ...refusal.reasons[0], fix: null, fixes: [] };
    post.mockRejectedValue(rejected(400, { ...refusal, reasons: [reason] }));
    const err = await signupForEvent(1, { intent: 'rsvp' }).catch((e) => e);
    expect(err.reasons[0].fix).toBeNull();
    expect(err.reasons[0].fixes).toEqual([]);
  });

  it('treats a malformed structured refusal as a contract error', async () => {
    post.mockRejectedValue(
      rejected(400, { error: 'x', reasons: [{ code: 'mmr_unverified' }] }),
    );
    await expect(signupForEvent(1, { intent: 'rsvp' })).rejects.toBeInstanceOf(
      ZodError,
    );
    expect(logged.error).toHaveBeenCalled();
  });

  it('leaves plain validation errors as ordinary API errors', async () => {
    for (const body of [
      { error: 'Invalid intent.', reasons: [] },
      { intent: ['Not a valid choice.'] },
    ]) {
      const original = rejected(400, body);
      post.mockRejectedValue(original);
      const err = await signupForEvent(1, { intent: 'rsvp' }).catch((e) => e);
      expect(err).toBe(original);
      expect(err).not.toBeInstanceOf(SignupAdmissionError);
    }
  });

  it('leaves server errors untouched', async () => {
    const original = rejected(500, refusal);
    post.mockRejectedValue(original);
    await expect(signupForEvent(1, { intent: 'rsvp' })).rejects.toBe(original);
  });
});
