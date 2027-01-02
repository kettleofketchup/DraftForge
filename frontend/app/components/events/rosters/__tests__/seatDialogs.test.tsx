// @vitest-environment jsdom
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { EventSignupType } from '~/components/events/schemas';
import type { UserType } from '~/components/user/types';
import { GrantSeatDialog } from '../GrantSeatDialog';
import { HoldSeatDialog } from '../HoldSeatDialog';
import { ReleaseSeatDialog } from '../ReleaseSeatDialog';
import { RosterSeatChip } from '../RosterSeatChip';
import { seatsBySignup } from '../seats';

const CAPTAIN = { id: 3, kind: 'captain' as const, label: '', signup: null };

function candidate(id: number, pk: number, username: string, status: string) {
  return {
    signup: { id, user: pk, status, commitment: 'main' } as EventSignupType,
    user: { pk, username } as UserType,
  };
}

describe('GrantSeatDialog', () => {
  it('needs a member and a reason, then sends both', async () => {
    const onGrant = vi.fn().mockResolvedValue(true);
    const onOpenChange = vi.fn();
    render(
      <GrantSeatDialog
        open
        onOpenChange={onOpenChange}
        seat={CAPTAIN}
        candidates={[
          candidate(10, 1, 'alice', 'waitlisted'),
          candidate(11, 2, 'bob', 'approved'),
        ]}
        submitting={false}
        onGrant={onGrant}
      />,
    );
    expect(screen.getByText('Grant Captain seat')).toBeTruthy();
    expect(screen.getByText('Waitlist')).toBeTruthy();
    expect(screen.getByText('Signed up')).toBeTruthy();
    const confirm = screen.getByTestId('grant-seat-confirm');
    expect((confirm as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByTestId('grant-seat-option-1'));
    await waitFor(() =>
      expect(screen.getByTestId('grant-seat-picked').textContent).toBe('alice'),
    );
    expect((confirm as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByTestId('grant-seat-reason'), {
      target: { value: 'Captain pick' },
    });
    await waitFor(() =>
      expect((confirm as HTMLButtonElement).disabled).toBe(false),
    );
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(onGrant).toHaveBeenCalledWith({
      signup_id: 10,
      reason: 'Captain pick',
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('preselects initialSignupId so only a reason is needed', async () => {
    const onGrant = vi.fn().mockResolvedValue(true);
    render(
      <GrantSeatDialog
        open
        onOpenChange={vi.fn()}
        seat={CAPTAIN}
        candidates={[
          candidate(10, 1, 'alice', 'waitlisted'),
          candidate(11, 2, 'bob', 'approved'),
        ]}
        submitting={false}
        onGrant={onGrant}
        initialSignupId={11}
      />,
    );
    expect(screen.getByTestId('grant-seat-picked').textContent).toBe('bob');
    fireEvent.change(screen.getByTestId('grant-seat-reason'), {
      target: { value: 'Sorted' },
    });
    const confirm = screen.getByTestId(
      'grant-seat-confirm',
    ) as HTMLButtonElement;
    await waitFor(() => expect(confirm.disabled).toBe(false));
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(onGrant).toHaveBeenCalledWith({ signup_id: 11, reason: 'Sorted' });
  });

  it('keeps confirm disabled without initialSignupId until a pick', async () => {
    render(
      <GrantSeatDialog
        open
        onOpenChange={vi.fn()}
        seat={CAPTAIN}
        candidates={[candidate(10, 1, 'alice', 'waitlisted')]}
        submitting={false}
        onGrant={vi.fn()}
      />,
    );
    expect(screen.queryByTestId('grant-seat-picked')).toBeNull();
    fireEvent.change(screen.getByTestId('grant-seat-reason'), {
      target: { value: 'Sorted' },
    });
    const confirm = screen.getByTestId(
      'grant-seat-confirm',
    ) as HTMLButtonElement;
    await waitFor(() =>
      expect(
        (screen.getByTestId('grant-seat-reason') as HTMLInputElement).value,
      ).toBe('Sorted'),
    );
    expect(confirm.disabled).toBe(true);
  });

  it('lists Maybe RSVPs under their own heading', () => {
    render(
      <GrantSeatDialog
        open
        onOpenChange={vi.fn()}
        seat={{ ...CAPTAIN, maybe_allowed: true }}
        candidates={[candidate(12, 3, 'carol', 'tentative')]}
        submitting={false}
        onGrant={vi.fn()}
      />,
    );
    expect(screen.getByText('Maybe')).toBeTruthy();
    expect(screen.getByTestId('grant-seat-option-3')).toBeTruthy();
  });
});

describe('HoldSeatDialog', () => {
  it('requires a note and validates the Discord id', async () => {
    const onHold = vi.fn().mockResolvedValue(true);
    render(
      <HoldSeatDialog
        open
        onOpenChange={() => {}}
        rosterName="Main"
        submitting={false}
        onHold={onHold}
      />,
    );
    const confirm = screen.getByTestId(
      'hold-seat-confirm',
    ) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('hold-seat-note'), {
      target: { value: 'Coach' },
    });
    fireEvent.change(screen.getByTestId('hold-seat-discord-id'), {
      target: { value: '123' },
    });
    await waitFor(() =>
      expect(
        screen.getByText('A Discord user ID is 17 to 20 digits.'),
      ).toBeTruthy(),
    );
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('hold-seat-discord-id'), {
      target: { value: '1'.repeat(18) },
    });
    await waitFor(() => expect(confirm.disabled).toBe(false));
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(onHold).toHaveBeenCalledWith({
      note: 'Coach',
      discord_id: '1'.repeat(18),
    });
  });
});

describe('ReleaseSeatDialog', () => {
  it('defaults to back in line and needs a reason', async () => {
    const onRelease = vi.fn().mockResolvedValue(true);
    render(
      <ReleaseSeatDialog
        open
        onOpenChange={() => {}}
        seat={{ ...CAPTAIN, signup: 10 }}
        occupantName="alice"
        submitting={false}
        onRelease={onRelease}
      />,
    );
    const confirm = screen.getByTestId(
      'release-seat-confirm',
    ) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('release-seat-reason'), {
      target: { value: 'Swap captains' },
    });
    await waitFor(() => expect(confirm.disabled).toBe(false));
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(onRelease).toHaveBeenCalledWith({
      to: 'fill',
      reason: 'Swap captains',
    });
  });
});

describe('RosterSeatChip and seatsBySignup', () => {
  it('names the seat and its occupant', () => {
    render(
      <>
        <RosterSeatChip seat={CAPTAIN} occupant="x" />
        <RosterSeatChip
          seat={{ id: 4, kind: 'reserved', label: 'Sponsor', signup: 9 }}
          occupant="bob"
        />
      </>,
    );
    expect(screen.getByTestId('roster-seat-chip-3').textContent).toBe(
      'Captain· Open',
    );
    expect(screen.getByTestId('roster-seat-chip-4').textContent).toBe(
      'Sponsor· bob',
    );
  });

  it('maps occupied seats by signup', () => {
    const seat = {
      id: 4,
      kind: 'reserved' as const,
      label: '',
      role_id: '',
      fill_mode: 'staff_grant' as const,
      maybe_allowed: false,
      held_for_discord_id: '',
      held_for_note: '',
      signup: 9,
      granted_by: null,
      granted_at: null,
    };
    const map = seatsBySignup([
      {
        id: 1,
        key: 'main',
        name: 'Main',
        order: 0,
        capacity: 4,
        gates: [],
        tournament: null,
        seats: [seat, { ...seat, id: 5, signup: null }],
      },
    ]);
    expect([...map.keys()]).toEqual([9]);
  });
});
