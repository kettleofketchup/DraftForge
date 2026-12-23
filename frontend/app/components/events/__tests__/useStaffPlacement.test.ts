// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { describe, expect, it, vi } from 'vitest';

import type { EventSignupType } from '~/components/events/schemas';
import type { AdminAddVars } from '~/hooks/useEvent';
import {
  PLACEMENT_CANCELLED,
  staffCanPlace,
  useStaffPlacement,
} from '../useStaffPlacement';

function axiosError(status: number, data: unknown): AxiosError {
  return new AxiosError('fail', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    data,
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

const notMember = axiosError(409, {
  code: 'override_required',
  blocked: false,
  violations: [
    {
      code: 'not_a_member',
      rule: 'membership-only',
      category: 'eligibility',
      message: 'Members only',
      blocking: false,
      params: {},
    },
  ],
});

const signup = { id: 3, user: 7 } as EventSignupType;

function setup(add: (vars: AdminAddVars) => Promise<EventSignupType>) {
  return renderHook(() => useStaffPlacement(add));
}

describe('useStaffPlacement', () => {
  it('adds an eligible member in one request', async () => {
    const add = vi.fn().mockResolvedValue(signup);
    const { result } = setup(add);

    let placed: EventSignupType | undefined;
    await act(async () => {
      placed = await result.current.place(7);
    });

    expect(placed).toBe(signup);
    expect(add).toHaveBeenCalledTimes(1);
    expect(add).toHaveBeenCalledWith({ userId: 7 });
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('waits for the override dialog and resends with codes and reason', async () => {
    const add = vi
      .fn()
      .mockRejectedValueOnce(notMember)
      .mockResolvedValueOnce(signup);
    const { result } = setup(add);

    let pending!: Promise<EventSignupType>;
    await act(async () => {
      pending = result.current.place(7, 'pre');
    });
    expect(result.current.dialogProps.open).toBe(true);
    expect(result.current.dialogProps.defaultReason).toBe('pre');
    expect(result.current.dialogProps.override?.violations[0]?.code).toBe(
      'not_a_member',
    );

    await act(() => result.current.dialogProps.onConfirm('Guest caster'));

    await expect(pending).resolves.toBe(signup);
    expect(add).toHaveBeenLastCalledWith({
      userId: 7,
      reason: 'Guest caster',
      acknowledged_codes: ['not_a_member'],
    });
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('rejects when staff cancel the override', async () => {
    const add = vi.fn().mockRejectedValueOnce(notMember);
    const { result } = setup(add);

    let pending!: Promise<EventSignupType>;
    await act(async () => {
      pending = result.current.place(7);
    });
    const settled = pending.catch((err: Error) => err.message);
    act(() => result.current.dialogProps.onOpenChange(false));

    await expect(settled).resolves.toBe(PLACEMENT_CANCELLED);
    expect(add).toHaveBeenCalledTimes(1);
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('keeps the dialog open while the confirmed request runs', async () => {
    let finish!: (value: EventSignupType) => void;
    const add = vi
      .fn()
      .mockRejectedValueOnce(notMember)
      .mockReturnValueOnce(
        new Promise<EventSignupType>((resolve) => {
          finish = resolve;
        }),
      );
    const { result } = setup(add);

    let pending!: Promise<EventSignupType>;
    await act(async () => {
      pending = result.current.place(7);
    });
    let confirming!: Promise<void>;
    act(() => {
      confirming = result.current.dialogProps.onConfirm('why');
    });
    expect(result.current.dialogProps.submitting).toBe(true);
    act(() => result.current.dialogProps.onOpenChange(false));
    expect(result.current.dialogProps.open).toBe(true);

    await act(async () => {
      finish(signup);
      await confirming;
    });
    await expect(pending).resolves.toBe(signup);
  });

  it('rejects with other errors without opening the dialog', async () => {
    const failure = axiosError(400, { error: 'User not found' });
    const add = vi.fn().mockRejectedValueOnce(failure);
    const { result } = setup(add);

    let outcome: unknown;
    await act(async () => {
      outcome = await result.current.place(7).catch((err: unknown) => err);
    });

    expect(outcome).toBe(failure);
    expect(result.current.dialogProps.open).toBe(false);
  });
});

describe('staffCanPlace', () => {
  it('follows the close mode', () => {
    expect(staffCanPlace('signups_open')).toBe(true);
    expect(staffCanPlace('roll_call')).toBe(true);
    expect(staffCanPlace('in_progress')).toBe(false);
    expect(staffCanPlace('in_progress', 'end')).toBe(true);
    expect(staffCanPlace('upcoming', 'end')).toBe(false);
  });
});
