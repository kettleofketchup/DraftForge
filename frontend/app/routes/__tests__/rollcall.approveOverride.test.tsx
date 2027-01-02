// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  screen,
  waitFor,
} from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { afterEach, expect, it, vi } from 'vitest';
import { h, renderRollCall, signup } from './rollcallHarness';

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function overrideRequired(): AxiosError {
  return new AxiosError('fail', 'ERR_BAD_REQUEST', undefined, undefined, {
    status: 409,
    statusText: '',
    data: {
      code: 'override_required',
      blocked: false,
      violations: [
        {
          code: 'gate_outside',
          rule: 'gate',
          category: 'seating',
          message: "Reported Dota MMR 2,400 is below Upper's 3,000 gate",
          blocking: false,
          params: {},
        },
      ],
    },
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

async function approveWithReason(reason: string) {
  fireEvent.keyDown(window, { key: '1' });
  await act(async () => {
    fireEvent.click(screen.getByTestId('mmr-modal-approve'));
  });
  fireEvent.change(screen.getByTestId('staff-reason-input'), {
    target: { value: reason },
  });
  await waitFor(() =>
    expect(screen.getByTestId('mmr-confirm-approve')).toBeEnabled(),
  );
  fireEvent.click(screen.getByTestId('mmr-confirm-approve'));
}

it('rollcall approve opens override dialog on 409', async () => {
  renderRollCall({
    event: { staff_reason_policy: 'placements' },
    signups: [signup(101, 'waitlisted')],
  });
  h.actions.approve.mutateAsync
    .mockRejectedValueOnce(overrideRequired())
    .mockResolvedValueOnce({});

  await approveWithReason('seat correction');

  expect(await screen.findByTestId('override-reason')).toHaveValue(
    'seat correction',
  );
  expect(screen.getByTestId('override-warning-dialog')).toHaveTextContent(
    'approving',
  );
  expect(h.toastError).not.toHaveBeenCalled();

  await act(async () => {
    fireEvent.click(screen.getByTestId('override-confirm'));
  });
  await waitFor(() =>
    expect(h.actions.approve.mutateAsync).toHaveBeenLastCalledWith({
      id: 101,
      mmr: 3200,
      reason: 'seat correction',
      acknowledged_codes: ['gate_outside'],
    }),
  );
  expect(h.actions.approve.mutateAsync).toHaveBeenCalledTimes(2);
  await waitFor(() =>
    expect(screen.queryByTestId('override-warning-dialog')).toBeNull(),
  );
  expect(h.toastError).not.toHaveBeenCalled();
});

it('rollcall approve override cancel is quiet', async () => {
  renderRollCall({
    event: { staff_reason_policy: 'placements' },
    signups: [signup(101, 'waitlisted')],
  });
  h.actions.approve.mutateAsync.mockRejectedValueOnce(overrideRequired());

  await approveWithReason('seat correction');
  await screen.findByTestId('override-reason');
  fireEvent.click(screen.getByRole('button', { name: /cancel/i }));

  await waitFor(() =>
    expect(screen.queryByTestId('override-warning-dialog')).toBeNull(),
  );
  expect(h.actions.approve.mutateAsync).toHaveBeenCalledOnce();
  expect(h.toastError).not.toHaveBeenCalled();
});
