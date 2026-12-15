// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { describe, expect, it, vi } from 'vitest';

const { toastError } = vi.hoisted(() => ({ toastError: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));

import { FriendIdDialog } from '../FriendIdDialog';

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

function renderDialog(onSave: (fid: string) => Promise<unknown>) {
  const onOpenChange = vi.fn();
  render(
    <FriendIdDialog
      open
      onOpenChange={onOpenChange}
      title="Set Friend ID"
      isSaving={false}
      onSave={onSave}
    />,
  );
  return { onOpenChange };
}

function typeAndSave(value: string) {
  fireEvent.change(screen.getByTestId('friend-id-dialog-input'), {
    target: { value },
  });
  fireEvent.click(screen.getByTestId('friend-id-dialog-save'));
}

describe('FriendIdDialog', () => {
  it('saves a valid ID and closes', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { onOpenChange } = renderDialog(onSave);
    typeAndSave(' 424242 ');
    await waitFor(() => expect(onSave).toHaveBeenCalledWith('424242'));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it('refuses a blank or non-numeric ID without saving', async () => {
    const onSave = vi.fn();
    renderDialog(onSave);
    typeAndSave('');
    expect(await screen.findByText('Enter a Friend ID')).toBeTruthy();
    typeAndSave('12ab');
    expect(
      await screen.findByText('Friend ID must be digits only'),
    ).toBeTruthy();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('shows a Friend ID refusal on the field and stays open', async () => {
    const onSave = vi.fn().mockRejectedValue(
      httpError(409, {
        code: 'steam_account_id_taken',
        error: 'Friend ID 424242 is already assigned to Bob.',
      }),
    );
    const { onOpenChange } = renderDialog(onSave);
    typeAndSave('424242');
    expect(
      await screen.findByText('Friend ID 424242 is already assigned to Bob.'),
    ).toBeTruthy();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it('toasts other failures', async () => {
    toastError.mockReset();
    const onSave = vi
      .fn()
      .mockRejectedValue(httpError(403, { detail: 'Not allowed.' }));
    renderDialog(onSave);
    typeAndSave('424242');
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Not allowed.'),
    );
  });
});
