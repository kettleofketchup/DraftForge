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

function reason(
  code: string,
  severity: 'block' | 'needs_approval' = 'needs_approval',
  params: Record<string, unknown> = {},
) {
  return {
    code,
    severity,
    rule: code,
    message: `${code} message`,
    fix: null,
    fixes: [],
    params,
  };
}

describe('trySignup pre-check', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows the refusal panel instead of the form when the form cannot fix a rule', async () => {
    const reasons = [
      reason('steam_id_missing'),
      reason('profile_incomplete', 'needs_approval', {
        missing: ['nickname', 'steam_id'],
      }),
    ];
    const showFeedback = vi.fn();
    const d = deps({
      steamGate: { steamAccountId: null },
      precheck: vi.fn().mockResolvedValue({
        admissible: false,
        reasons,
        has_registered_steam_id: false,
      }),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(showFeedback).toHaveBeenCalledWith('refused', reasons);
    expect(d.openModal).not.toHaveBeenCalled();
    expect(d.signup).not.toHaveBeenCalled();
  });

  it.each([
    ['a window that is not open', [reason('signup_window_not_open', 'block')]],
    ['a members-only refusal', [reason('not_a_member', 'block')]],
    ['a minimum MMR under refuse', [reason('below_min_mmr')]],
    ['proof staff have not validated', [reason('proof_missing')]],
    ['out-of-date proof', [reason('proof_stale')]],
    [
      'a missing Steam ID alongside missing proof',
      [reason('steam_id_missing'), reason('proof_missing')],
    ],
  ])('shows the panel for %s', async (_label, reasons) => {
    const showFeedback = vi.fn();
    const d = deps({
      precheck: vi.fn().mockResolvedValue({
        admissible: false,
        reasons,
        has_registered_steam_id: true,
      }),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(showFeedback).toHaveBeenCalledWith('refused', reasons);
    expect(d.signup).not.toHaveBeenCalled();
  });

  it('opens the form when every unmet rule is one the form collects', async () => {
    const showFeedback = vi.fn();
    const d = deps({
      steamGate: { steamAccountId: null },
      precheck: vi.fn().mockResolvedValue({
        admissible: false,
        reasons: [
          reason('steam_id_missing'),
          reason('profile_incomplete', 'needs_approval', {
            missing: ['steam_id'],
          }),
        ],
        has_registered_steam_id: false,
      }),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(d.openModal).toHaveBeenCalledWith('rsvp');
    expect(showFeedback).not.toHaveBeenCalled();
  });

  it('opens the form for a Steam ID only the Steam-games rule requires', async () => {
    const showFeedback = vi.fn();
    const d = deps({
      event: {
        ...event,
        require_steam_id: false,
        steam_id_required: true,
      } as never,
      steamGate: { steamAccountId: null },
      precheck: vi.fn().mockResolvedValue({
        admissible: false,
        reasons: [reason('steam_id_missing')],
        has_registered_steam_id: false,
      }),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(d.openModal).toHaveBeenCalledWith('rsvp');
    expect(showFeedback).not.toHaveBeenCalled();
  });

  it('keeps the usual flow for admissible approval reasons', async () => {
    const showFeedback = vi.fn();
    const d = deps({
      precheck: vi.fn().mockResolvedValue({
        admissible: true,
        reasons: [reason('mmr_unverified')],
        has_registered_steam_id: true,
      }),
      showFeedback,
    });
    await fastPathSignup(d);
    expect(showFeedback).not.toHaveBeenCalled();
    expect(d.signup).toHaveBeenCalled();
  });

  it('uses the backend Steam ID answer for the Friend ID gate', async () => {
    const d = deps({
      steamGate: { steamAccountId: null },
      precheck: vi.fn().mockResolvedValue({
        admissible: true,
        reasons: [],
        has_registered_steam_id: true,
      }),
    });
    await fastPathSignup(d);
    expect(d.openModal).not.toHaveBeenCalled();
    expect(d.signup).toHaveBeenCalledWith({ intent: 'rsvp', profile: {} });
  });

  it('falls back to the usual flow when the pre-check is unavailable', async () => {
    const d = deps({ precheck: vi.fn().mockResolvedValue(null) });
    await fastPathSignup(d);
    expect(d.signup).toHaveBeenCalled();
  });
});
