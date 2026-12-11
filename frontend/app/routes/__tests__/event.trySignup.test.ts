import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { fastPathSignup } from '~/components/events/EventSignupModal/fastPathSignup';
import { signupRefusalSchema } from '~/components/events/schemas';
import { GAME_TYPE } from '~/components/game/constants';

const event = {
  id: 1,
  game_type: GAME_TYPE.DEADLOCK,
  require_steam_id: true,
  require_profile_complete: false,
};

const NOT_FOUND = 'Steam has no account with Friend ID 123.';
const notFound = new SignupAdmissionError(
  signupRefusalSchema.parse({
    error: NOT_FOUND,
    reasons: [
      {
        code: 'steam_account_not_found',
        severity: 'block',
        rule: 'steam-account-exists',
        message: NOT_FOUND,
        fix: null,
        fixes: [],
        params: { account_id: 123 },
      },
    ],
    code: 'steam_account_not_found',
    field: 'steam_account_id',
  }),
  400,
);

function deps(overrides: Record<string, unknown> = {}) {
  return {
    event: event as never,
    intent: 'rsvp' as const,
    profile: null,
    steamGate: { steamAccountId: 123 },
    signup: vi.fn().mockResolvedValue({ status: 'confirmed' }),
    refetchProfile: vi.fn().mockResolvedValue({ data: null }),
    openModal: vi.fn(),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
    ...overrides,
  };
}

describe('trySignup fast path', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('signs up directly when nothing is missing', async () => {
    const d = deps();
    await fastPathSignup(d);
    expect(d.signup).toHaveBeenCalledWith({ intent: 'rsvp', profile: {} });
    expect(d.toastSuccess).toHaveBeenCalled();
    expect(d.openModal).not.toHaveBeenCalled();
  });

  it('opens the modal without a request for a flagged Friend ID', async () => {
    const d = deps({
      steamGate: { steamAccountId: 123, steamAccountNotFound: true },
    });
    await fastPathSignup(d);
    expect(d.signup).not.toHaveBeenCalled();
    expect(d.openModal).toHaveBeenCalledWith('rsvp');
  });

  it('opens the modal when Steam could not find the stored Friend ID', async () => {
    const showFeedback = vi.fn();
    const d = deps({
      signup: vi.fn().mockRejectedValue(notFound),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(d.openModal).toHaveBeenCalledWith('rsvp');
    expect(showFeedback).not.toHaveBeenCalled();
    expect(d.toastError).not.toHaveBeenCalled();
    expect(d.refetchProfile).not.toHaveBeenCalled();
  });

  it('toasts other refusals', async () => {
    const d = deps({
      intent: 'tentative',
      signup: vi.fn().mockRejectedValue({
        response: {
          status: 429,
          data: {
            error: 'Too many lookups',
            code: 'steam_lookup_rate_limited',
          },
        },
      }),
    });
    await fastPathSignup(d);
    expect(d.toastError).toHaveBeenCalledWith('Too many lookups');
    expect(d.openModal).not.toHaveBeenCalled();
  });

  it('opens the modal for a require_profile_complete event without a Friend ID', async () => {
    const d = deps({
      event: {
        ...event,
        require_steam_id: false,
        require_profile_complete: true,
      },
      steamGate: { steamAccountId: null },
    });
    await fastPathSignup(d);
    expect(d.openModal).toHaveBeenCalledWith('rsvp');
  });
});
