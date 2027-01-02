import { describe, expect, it, vi } from 'vitest';

import {
  HELD_APPROVE_HINT,
  signupRowActions,
  type SignupRowActionContext,
  type SignupRowSurface,
} from '~/components/events/page/signupRowActions';
import type { EventSignupType } from '~/components/events/schemas';
import type { useSignupActionMutations } from '~/hooks/useEvent';

const signupActions = new Proxy(
  {},
  { get: () => ({ mutateAsync: vi.fn(), isPending: false }) },
) as unknown as ReturnType<typeof useSignupActionMutations>;

function signup(overrides: Partial<EventSignupType> = {}): EventSignupType {
  return {
    id: 7,
    event: 1,
    user: 107,
    username: 'user_107',
    status: 'pending_approval',
    placement: 'fill',
    unmet_requirements: [],
    ...overrides,
  } as unknown as EventSignupType;
}

function ctx(
  overrides: Partial<SignupRowActionContext> = {},
): SignupRowActionContext {
  return {
    isAdmin: true,
    surface: 'board',
    currentUserId: 1,
    autoApprove: true,
    canTransfer: true,
    canShowHistory: true,
    signupActions,
    open: {
      approve: vi.fn(),
      remove: vi.fn(),
      transfer: vi.fn(),
      friendId: vi.fn(),
      history: vi.fn(),
    },
    act: {
      demote: vi.fn(),
      confirm: vi.fn(),
      unconfirm: vi.fn(),
      restore: vi.fn(),
      voidWithdrawal: vi.fn(),
    },
    ...overrides,
  };
}

const ids = (s: EventSignupType, c: SignupRowActionContext) =>
  signupRowActions(s, c).map((a) => a.id);
const find = (s: EventSignupType, c: SignupRowActionContext, id: string) =>
  signupRowActions(s, c).find((a) => a.id === id);

describe('signupRowActions', () => {
  it('lists a pending row for staff on the board with the existing ids', () => {
    const s = signup();
    const actions = signupRowActions(s, ctx());
    expect(actions.map((a) => a.id)).toEqual([
      'approve',
      'demote',
      'transfer',
      'history',
      'remove',
    ]);
    expect(actions[0].testId).toBe('approve-signup-7');
    expect(actions[1].testId).toBe('waitlist-signup-7');
    expect(actions[1].label).toBe('Waitlist');
    expect(actions.at(-1)!.testId).toBe('signup-remove-7');
  });

  it('adds ids to confirm and unconfirm', () => {
    expect(find(signup({ status: 'approved' }), ctx(), 'confirm')?.testId).toBe(
      'signup-confirm-7',
    );
    expect(
      find(signup({ status: 'confirmed' }), ctx(), 'unconfirm')?.testId,
    ).toBe('signup-unconfirm-7');
    expect(ids(signup({ status: 'approved' }), ctx())).toEqual([
      'confirm',
      'demote',
      'transfer',
      'history',
      'remove',
    ]);
  });

  it.each([
    ['awaiting_sort', HELD_APPROVE_HINT.awaiting_sort],
    ['out_of_range', HELD_APPROVE_HINT.out_of_range],
  ] as const)('holds approve on a %s waitlisted row', (placement, hint) => {
    const approve = find(
      signup({ status: 'waitlisted', placement }),
      ctx(),
      'approve',
    );
    expect(approve?.disabled).toBe(true);
    expect(approve?.hint).toBe(hint);
    expect(approve?.testId).toBe('approve-signup-7');
  });

  it('keeps approve enabled on a fill waitlisted row', () => {
    const approve = find(signup({ status: 'waitlisted' }), ctx(), 'approve');
    expect(approve?.disabled).toBe(false);
    expect(approve?.hint).toBeUndefined();
  });

  it('gives members no actions', () => {
    expect(signupRowActions(signup(), ctx({ isAdmin: false }))).toEqual([]);
  });

  it('offers restore and no transfer on a removed row', () => {
    const removed = ctx({ surface: 'removed' });
    const cancelled = signup({ status: 'cancelled' });
    const restore = find(cancelled, removed, 'restore');
    expect(restore?.testId).toBe('event-restore-btn');
    expect(ids(cancelled, removed)).not.toContain('void');
    expect(ids(cancelled, removed)).not.toContain('transfer');
    expect(ids(cancelled, removed)).not.toContain('remove');
    const withdrawal = signup({
      status: 'cancelled',
      can_void_withdrawal: true,
    });
    expect(find(withdrawal, removed, 'void')?.testId).toBe(
      'event-void-withdrawal-btn',
    );
    expect(ids(signup(), removed)).not.toContain('transfer');
  });

  it('omits transfer when spot transfer is closed', () => {
    expect(ids(signup(), ctx({ canTransfer: false }))).not.toContain(
      'transfer',
    );
  });

  it.each<[SignupRowSurface, boolean]>([
    ['board', true],
    ['maybe', false],
    ['removed', false],
  ])('offers Friend ID on %s: %s', (surface, shown) => {
    const s = signup({ unmet_requirements: ['steam_id_missing'] });
    const friendId = find(s, ctx({ surface }), 'friend-id');
    expect(!!friendId).toBe(shown);
    if (friendId) expect(friendId.testId).toBe('signup-set-friend-id-7');
  });

  it('never offers staff their own Friend ID', () => {
    const s = signup({ user: 1, unmet_requirements: ['steam_id_missing'] });
    expect(ids(s, ctx())).not.toContain('friend-id');
  });

  it('keys history by user id', () => {
    const history = find(signup(), ctx(), 'history');
    expect(history?.testId).toBe('signup-history-btn-user-107');
    expect(ids(signup(), ctx({ canShowHistory: false }))).not.toContain(
      'history',
    );
  });

  it('runs the matching opener or action', () => {
    const c = ctx();
    const s = signup();
    find(s, c, 'approve')!.run();
    find(s, c, 'demote')!.run();
    find(s, c, 'remove')!.run();
    expect(c.open.approve).toHaveBeenCalledWith(s);
    expect(c.act.demote).toHaveBeenCalledWith(s);
    expect(c.open.remove).toHaveBeenCalledWith(s);
  });
});
