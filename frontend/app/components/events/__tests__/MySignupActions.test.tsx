// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MySignupActions } from '../MySignupActions';
import type { EventSignupType } from '../schemas';

function signup(status: string): EventSignupType {
  return { id: 7, user: 3, status } as unknown as EventSignupType;
}

function renderActions(
  mySignup: EventSignupType | undefined,
  overrides: Partial<Parameters<typeof MySignupActions>[0]> = {},
) {
  const props = {
    mySignup,
    signupsOpen: true,
    allowUserSignups: true,
    signupDisabled: false,
    cancelPending: false,
    transferOpen: false,
    onSignup: vi.fn(),
    onCancel: vi.fn(),
    onTransfer: vi.fn(),
    ...overrides,
  };
  render(<MySignupActions {...props} />);
  return props;
}

describe('MySignupActions', () => {
  it('shows the dropped notice with no Cancel or Tentative action', () => {
    renderActions(signup('dropped'));
    expect(screen.getByText('You were dropped from this event')).toBeTruthy();
    expect(screen.getByText('Dropped')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /cancel/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /tentative/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /sign up/i })).toBeNull();
  });

  it('shows the dropped notice after signups close', () => {
    renderActions(signup('dropped'), { signupsOpen: false });
    expect(screen.getByText('You were dropped from this event')).toBeTruthy();
  });

  it('still offers Cancel RSVP to an approved signup', () => {
    const props = renderActions(signup('approved'));
    fireEvent.click(screen.getByTestId('event-cancel-rsvp-btn'));
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('You were dropped from this event')).toBeNull();
  });

  it('offers Sign Up and Tentative when not signed up', () => {
    const props = renderActions(undefined);
    fireEvent.click(screen.getByTestId('event-signup-btn'));
    fireEvent.click(screen.getByTestId('event-tentative-btn'));
    expect(props.onSignup).toHaveBeenNthCalledWith(1, 'rsvp');
    expect(props.onSignup).toHaveBeenNthCalledWith(2, 'tentative');
  });

  it('offers upgrade and Cancel to a tentative signup', () => {
    const props = renderActions(signup('tentative'));
    fireEvent.click(screen.getByTestId('event-upgrade-rsvp-btn'));
    fireEvent.click(screen.getByTestId('event-cancel-tentative-btn'));
    expect(props.onSignup).toHaveBeenCalledWith('rsvp');
    expect(props.onCancel).toHaveBeenCalledTimes(1);
  });

  it('treats a Maybe on the fill list like a tentative signup', () => {
    const maybe = {
      ...signup('waitlisted'),
      commitment: 'maybe',
    } as EventSignupType;
    const props = renderActions(maybe);
    expect(screen.getByTestId('event-my-signup-maybe').textContent).toBe(
      'Maybe, on the fill list',
    );
    fireEvent.click(screen.getByTestId('event-upgrade-rsvp-btn'));
    fireEvent.click(screen.getByTestId('event-cancel-tentative-btn'));
    expect(props.onSignup).toHaveBeenCalledWith('rsvp');
    expect(props.onCancel).toHaveBeenCalledTimes(1);
  });

  it('keeps Cancel RSVP for a waitlisted Main signup', () => {
    renderActions({
      ...signup('waitlisted'),
      commitment: 'main',
    } as EventSignupType);
    expect(screen.queryByTestId('event-my-signup-maybe')).toBeNull();
    expect(screen.getByTestId('event-cancel-rsvp-btn')).toBeTruthy();
  });

  it('renders no actions while signups are closed', () => {
    const { container } = render(
      <MySignupActions
        mySignup={signup('approved')}
        signupsOpen={false}
        allowUserSignups
        signupDisabled={false}
        cancelPending={false}
        transferOpen={false}
        onSignup={vi.fn()}
        onCancel={vi.fn()}
        onTransfer={vi.fn()}
      />,
    );
    expect(container.textContent).toBe('');
  });

  it('tells members organizers manage sign-ups when self-serve is off', () => {
    renderActions(undefined, { allowUserSignups: false });
    expect(screen.getByTestId('event-signups-managed')).toBeTruthy();
    expect(screen.queryByTestId('event-signup-btn')).toBeNull();
  });

  it('keeps Cancel but hides upgrade for a tentative signup when self-serve is off', () => {
    renderActions(signup('tentative'), { allowUserSignups: false });
    expect(screen.queryByTestId('event-upgrade-rsvp-btn')).toBeNull();
    expect(screen.getByTestId('event-cancel-tentative-btn')).toBeTruthy();
  });

  it('shows the pending-approval note next to Cancel RSVP', () => {
    renderActions(signup('pending_approval'));
    expect(screen.getByTestId('event-my-signup-pending').textContent).toBe(
      'Pending approval',
    );
    expect(screen.getByTestId('event-cancel-rsvp-btn')).toBeTruthy();
  });

  describe('Give my place', () => {
    it.each([
      'approved',
      'confirmed',
      'rsvp',
      'pending_approval',
      'waitlisted',
      'tentative',
    ])('shows for a %s place when transfer is open', (status) => {
      const props = renderActions(signup(status), { transferOpen: true });
      const button = screen.getByTestId('event-transfer-spot-btn');
      expect(button.textContent).toContain('Give my place');
      fireEvent.click(button);
      expect(props.onTransfer).toHaveBeenCalledTimes(1);
    });

    it('shows during roll call while the other signup actions stay hidden', () => {
      renderActions(signup('approved'), {
        transferOpen: true,
        signupsOpen: false,
      });
      expect(screen.getByTestId('event-transfer-spot-btn')).toBeTruthy();
      expect(screen.queryByTestId('event-cancel-rsvp-btn')).toBeNull();
      expect(screen.queryByTestId('event-signup-btn')).toBeNull();
    });

    it('keeps the pending note next to it during roll call', () => {
      renderActions(signup('pending_approval'), {
        transferOpen: true,
        signupsOpen: false,
      });
      expect(screen.getByTestId('event-my-signup-pending')).toBeTruthy();
      expect(screen.getByTestId('event-transfer-spot-btn')).toBeTruthy();
    });

    it('is hidden when transfer is not open', () => {
      renderActions(signup('approved'));
      expect(screen.queryByTestId('event-transfer-spot-btn')).toBeNull();
    });

    it.each(['cancelled', 'rejected', 'dropped'])(
      'is hidden for a %s signup',
      (status) => {
        renderActions(signup(status), { transferOpen: true });
        expect(screen.queryByTestId('event-transfer-spot-btn')).toBeNull();
      },
    );

    it('is hidden without a signup', () => {
      renderActions(undefined, { transferOpen: true });
      expect(screen.queryByTestId('event-transfer-spot-btn')).toBeNull();
    });
  });

  describe('Add Steam ID', () => {
    function held(unmet: string[], status = 'pending_approval') {
      return {
        ...signup(status),
        unmet_requirements: unmet,
      } as EventSignupType;
    }

    it('offers Add Steam ID to a signup held on a missing Friend ID', () => {
      const onAddFriendId = vi.fn();
      renderActions(held(['steam_id_missing', 'mmr_unverified']), {
        onAddFriendId,
      });
      fireEvent.click(screen.getByTestId('event-add-friend-id-btn'));
      expect(onAddFriendId).toHaveBeenCalledTimes(1);
    });

    it('still offers it after signups close', () => {
      renderActions(held(['steam_id_missing']), {
        signupsOpen: false,
        onAddFriendId: vi.fn(),
      });
      expect(screen.getByTestId('event-add-friend-id-btn')).toBeTruthy();
    });

    it.each([
      ['another reason', held(['mmr_unverified'])],
      ['an approved signup', held(['steam_id_missing'], 'approved')],
    ])('hides it for %s', (_label, mySignup) => {
      renderActions(mySignup, { onAddFriendId: vi.fn() });
      expect(screen.queryByTestId('event-add-friend-id-btn')).toBeNull();
    });

    it('hides it without a handler', () => {
      renderActions(held(['steam_id_missing']));
      expect(screen.queryByTestId('event-add-friend-id-btn')).toBeNull();
    });
  });
});
