// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { toast } from 'sonner';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventType } from '../schemas';
import { StartRollCallDialog } from '../StartRollCallDialog';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const started = { id: 7, state: 'roll_call' } as EventType;

function Location() {
  return <div data-testid="location">{useLocation().pathname}</div>;
}

function renderDialog(mutateAsync: () => Promise<EventType>) {
  const props = {
    onOpenChange: vi.fn(),
    onStarted: vi.fn(),
    onFailed: vi.fn(),
  };
  render(
    <MemoryRouter initialEntries={['/']}>
      <StartRollCallDialog
        event={{ id: 7, name: 'Night 4' }}
        open
        startRollCall={{ mutateAsync }}
        {...props}
      />
      <Location />
    </MemoryRouter>,
  );
  return props;
}

const confirm = () =>
  fireEvent.click(screen.getByTestId('event-rollcall-dialog-confirm'));

beforeEach(() => vi.clearAllMocks());

describe('StartRollCallDialog', () => {
  it('explains what starting roll call does', () => {
    renderDialog(vi.fn());
    expect(
      screen.getByText(
        'Freeze signups and begin roll call for "Night 4"? Players will need to be confirmed before the tournament can start.',
      ),
    ).toBeTruthy();
  });

  it('starts roll call and goes to the roll call page', async () => {
    const mutateAsync = vi.fn().mockResolvedValue(started);
    const { onStarted, onFailed, onOpenChange } = renderDialog(mutateAsync);
    expect(mutateAsync).not.toHaveBeenCalled();
    confirm();

    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/rollcall/7'),
    );
    expect(mutateAsync).toHaveBeenCalledTimes(1);
    expect(toast.success).toHaveBeenCalledWith('Roll call started');
    expect(onStarted).toHaveBeenCalledWith(started);
    expect(onFailed).not.toHaveBeenCalled();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it('stays on the page when the request fails', async () => {
    const { onStarted, onFailed, onOpenChange } = renderDialog(
      vi.fn().mockRejectedValue(new Error('no')),
    );
    confirm();

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(toast.error).toHaveBeenCalledWith('Failed to start roll call');
    expect(onFailed).toHaveBeenCalledTimes(1);
    expect(onStarted).not.toHaveBeenCalled();
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/$/);
  });
});
