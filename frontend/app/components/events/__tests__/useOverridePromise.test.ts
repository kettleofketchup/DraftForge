// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { describe, expect, it, vi } from 'vitest';

import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import {
  isOverrideCancelled,
  OverrideCancelledError,
  useOverridePromise,
} from '../useOverridePromise';

function axiosError(status: number, data: unknown): AxiosError {
  return new AxiosError('fail', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    data,
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

function overrideRequired(blocked = false): AxiosError {
  return axiosError(409, {
    code: 'override_required',
    blocked,
    violations: [
      {
        code: 'over_capacity',
        rule: 'capacity',
        category: 'seating',
        message: 'Upper is full',
        blocking: blocked,
        params: {},
      },
    ],
  });
}

type Vars = { id: number };
type Sent = Vars & OverrideAcknowledgement;

function setup(
  send: (vars: Sent) => Promise<string>,
  cancelledMessage?: string,
) {
  return renderHook(() =>
    useOverridePromise<Vars, string>(send, (v) => `placing #${v.id}`, {
      cancelledMessage,
    }),
  );
}

describe('useOverridePromise', () => {
  it('sends first without codes and resolves', async () => {
    const send = vi.fn().mockResolvedValue('ok');
    const { result } = setup(send);

    let out: string | undefined;
    await act(async () => {
      out = await result.current.run({ id: 4 });
    });

    expect(out).toBe('ok');
    expect(send).toHaveBeenCalledExactlyOnceWith({
      id: 4,
      acknowledged_codes: [],
    });
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('opens the dialog on 409 and resends codes and reason on confirm', async () => {
    const send = vi
      .fn()
      .mockRejectedValueOnce(overrideRequired())
      .mockResolvedValueOnce('ok');
    const { result } = setup(send);

    let pending!: Promise<string>;
    await act(async () => {
      pending = result.current.run({ id: 4 }, 'pre');
    });
    expect(send).toHaveBeenNthCalledWith(1, {
      id: 4,
      acknowledged_codes: [],
      reason: 'pre',
    });
    expect(result.current.dialogProps.open).toBe(true);
    expect(result.current.dialogProps.subject).toBe('placing #4');
    expect(result.current.dialogProps.defaultReason).toBe('pre');

    await act(() => result.current.dialogProps.onConfirm('Needed a sub'));

    await expect(pending).resolves.toBe('ok');
    expect(send).toHaveBeenLastCalledWith({
      id: 4,
      acknowledged_codes: ['over_capacity'],
      reason: 'Needed a sub',
    });
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('cannot confirm a blocked override', async () => {
    const send = vi.fn().mockRejectedValueOnce(overrideRequired(true));
    const { result } = setup(send);

    await act(async () => {
      void result.current.run({ id: 4 }).catch(() => undefined);
    });
    expect(result.current.dialogProps.override?.blocked).toBe(true);

    await act(() => result.current.dialogProps.onConfirm('why'));
    expect(send).toHaveBeenCalledTimes(1);
    expect(result.current.dialogProps.open).toBe(true);
  });

  it('rejects with OverrideCancelledError carrying the message on cancel', async () => {
    const send = vi.fn().mockRejectedValueOnce(overrideRequired());
    const { result } = setup(send, 'Not placed.');

    let pending!: Promise<string>;
    await act(async () => {
      pending = result.current.run({ id: 4 });
    });
    const settled = pending.catch((err: unknown) => err);
    act(() => result.current.dialogProps.onOpenChange(false));

    const err = await settled;
    expect(err).toBeInstanceOf(OverrideCancelledError);
    expect(isOverrideCancelled(err)).toBe(true);
    expect((err as Error).message).toBe('Not placed.');
    expect(send).toHaveBeenCalledTimes(1);
    expect(result.current.dialogProps.open).toBe(false);
  });

  it('ignores a close while the confirmed request is submitting', async () => {
    let finish!: (value: string) => void;
    const send = vi
      .fn()
      .mockRejectedValueOnce(overrideRequired())
      .mockReturnValueOnce(
        new Promise<string>((resolve) => {
          finish = resolve;
        }),
      );
    const { result } = setup(send);

    let pending!: Promise<string>;
    await act(async () => {
      pending = result.current.run({ id: 4 });
    });
    let confirming!: Promise<void>;
    act(() => {
      confirming = result.current.dialogProps.onConfirm('why');
    });
    expect(result.current.dialogProps.submitting).toBe(true);
    act(() => result.current.dialogProps.onOpenChange(false));
    expect(result.current.dialogProps.open).toBe(true);

    await act(async () => {
      finish('ok');
      await confirming;
    });
    await expect(pending).resolves.toBe('ok');
  });

  it('rejects other errors without opening the dialog', async () => {
    const failure = axiosError(400, { error: 'Seat not on this roster.' });
    const send = vi.fn().mockRejectedValueOnce(failure);
    const { result } = setup(send);

    let outcome: unknown;
    await act(async () => {
      outcome = await result.current.run({ id: 4 }).catch((e: unknown) => e);
    });
    expect(outcome).toBe(failure);
    expect(isOverrideCancelled(outcome)).toBe(false);
    expect(result.current.dialogProps.open).toBe(false);
  });

  it.each([
    ['a', 'a'],
    ['x'.repeat(500), 'x'.repeat(500)],
    ['x'.repeat(501), ''],
  ])(
    'prefills a default reason only within 1-500 chars',
    async (given, shown) => {
      const send = vi.fn().mockRejectedValueOnce(overrideRequired());
      const { result } = setup(send);

      await act(async () => {
        void result.current.run({ id: 4 }, given).catch(() => undefined);
      });
      expect(result.current.dialogProps.open).toBe(true);
      expect(result.current.dialogProps.defaultReason).toBe(shown);
    },
  );
});
