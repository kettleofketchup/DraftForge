// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { describe, expect, it, vi } from 'vitest';

import type { EventSignupType } from '~/components/events/schemas';
import { isOverrideCancelled } from '../useOverridePromise';
import { usePlaceSignup } from '../usePlaceSignup';

const row = { id: 3, user: 7 } as EventSignupType;

const overCapacity = new AxiosError(
  'fail',
  'ERR_BAD_REQUEST',
  undefined,
  undefined,
  {
    status: 409,
    statusText: '',
    data: {
      code: 'override_required',
      blocked: false,
      violations: [
        {
          code: 'over_capacity',
          rule: 'capacity',
          category: 'seating',
          message: 'Upper is full',
          blocking: false,
          params: {},
        },
      ],
    },
    headers: {},
    config: { headers: new AxiosHeaders() },
  },
);

describe('usePlaceSignup', () => {
  it('sends the target plus the reason', async () => {
    const place = vi.fn().mockResolvedValue(row);
    const { result } = renderHook(() => usePlaceSignup(place));

    let out: EventSignupType | undefined;
    await act(async () => {
      out = await result.current.place(
        { id: 3, name: 'Ana' },
        { roster_key: 'upper', list: 'main', force_main: true },
        'Short a player',
      );
    });

    expect(out).toBe(row);
    expect(place).toHaveBeenCalledExactlyOnceWith({
      id: 3,
      body: {
        roster_key: 'upper',
        list: 'main',
        force_main: true,
        reason: 'Short a player',
      },
    });
  });

  it('resends acknowledged codes after confirm', async () => {
    const place = vi
      .fn()
      .mockRejectedValueOnce(overCapacity)
      .mockResolvedValueOnce(row);
    const { result } = renderHook(() => usePlaceSignup(place));

    let pending!: Promise<EventSignupType>;
    await act(async () => {
      pending = result.current.place(
        { id: 3, name: 'Ana' },
        { roster_key: 'upper', list: 'main', force_main: true },
      );
    });
    expect(place.mock.calls[0]?.[0]).toEqual({
      id: 3,
      body: { roster_key: 'upper', list: 'main', force_main: true },
    });
    await act(() => result.current.dialogProps.onConfirm('Sub needed'));

    await expect(pending).resolves.toBe(row);
    expect(place).toHaveBeenLastCalledWith({
      id: 3,
      body: {
        roster_key: 'upper',
        list: 'main',
        force_main: true,
        reason: 'Sub needed',
        acknowledged_codes: ['over_capacity'],
      },
    });
  });

  it.each([
    [{ roster_key: 'upper', list: 'main' as const }, 'placing Ana'],
    [{ roster_key: 'upper', list: 'fill' as const }, 'placing Ana'],
    [{ roster_key: 'upper', list: 'seat' as const, seat_id: 9 }, 'seating Ana'],
  ])('names the subject for %o', async (target, subject) => {
    const place = vi.fn().mockRejectedValueOnce(overCapacity);
    const { result } = renderHook(() => usePlaceSignup(place));

    await act(async () => {
      void result.current
        .place({ id: 3, name: 'Ana' }, target)
        .catch(() => undefined);
    });
    expect(result.current.dialogProps.subject).toBe(subject);
  });

  it('rejects with a cancel error when staff close the dialog', async () => {
    const place = vi.fn().mockRejectedValueOnce(overCapacity);
    const { result } = renderHook(() => usePlaceSignup(place));

    let pending!: Promise<EventSignupType>;
    await act(async () => {
      pending = result.current.place(
        { id: 3 },
        { roster_key: 'upper', list: 'main' },
      );
    });
    expect(result.current.dialogProps.subject).toBe('placing this member');
    const settled = pending.catch((err: unknown) => err);
    act(() => result.current.dialogProps.onOpenChange(false));
    expect(isOverrideCancelled(await settled)).toBe(true);
  });
});
