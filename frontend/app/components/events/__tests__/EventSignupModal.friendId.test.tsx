// @vitest-environment jsdom
import { useMutation } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { GAME_TYPE } from '~/components/game/constants';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { EventSignupModal } from '../EventSignupModal';
import { signupRefusalSchema, type EventType } from '../schemas';
import { event, Wrapper } from './eventModalFixtures';

const h = vi.hoisted(() => ({ signup: vi.fn() }));

vi.mock('~/hooks/useEvent', () => ({
  useSignupMutation: () => useMutation({ mutationFn: h.signup }),
}));

const NOT_FOUND =
  'Steam has no account with Friend ID 123. Check the number on your Dota 2 profile or Steam friends page and enter it again. Entering the same number checks it again.';

function refusal(status: number, data: Record<string, unknown>) {
  return { response: { status, data: { reasons: [], ...data } } };
}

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

function RouterWrapper({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter>
      <Wrapper>{children}</Wrapper>
    </MemoryRouter>
  );
}

function renderModal({
  overrides = {},
  steamAccountId = null,
  steamAccountNotFound = false,
}: {
  overrides?: Partial<EventType>;
  steamAccountId?: number | null;
  steamAccountNotFound?: boolean;
} = {}) {
  render(
    <EventSignupModal
      event={{
        ...event,
        game_type: GAME_TYPE.DEADLOCK,
        require_steam_id: true,
        ...overrides,
      }}
      intent="rsvp"
      profile={null}
      steamAccountId={steamAccountId}
      steamAccountNotFound={steamAccountNotFound}
      open
      onOpenChange={() => {}}
    />,
    { wrapper: RouterWrapper },
  );
}

async function submit() {
  const button = screen.getByTestId('event-signup-submit-btn');
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
}

function setUser(extra: Partial<UserType> = {}) {
  useUserStore.setState({
    currentUser: { pk: 7, username: 'player', ...extra } as UserType,
  });
}

describe('EventSignupModal Friend ID checks', () => {
  beforeEach(() => {
    h.signup.mockReset();
    setUser();
  });

  it('shows a flagged Friend ID editable and prefilled, with the hint', () => {
    renderModal({ steamAccountId: 123, steamAccountNotFound: true });

    expect(
      screen.queryByTestId('signup-prefilled-summary-friend-id'),
    ).toBeNull();
    expect(screen.getByTestId('signup-friend-id')).toHaveValue('123');
    expect(
      screen.getByTestId('signup-friend-id-not-found-hint'),
    ).toHaveTextContent(
      "Steam couldn't find 123. Check the number on your Dota 2 profile or Steam friends page.",
    );
  });

  it('puts a not-found refusal of a typed ID on the field, not the alert', async () => {
    h.signup.mockRejectedValue(notFound);
    renderModal();
    fireEvent.change(screen.getByTestId('signup-friend-id'), {
      target: { value: '123' },
    });
    await submit();

    expect(await screen.findByText(NOT_FOUND)).toBeInTheDocument();
    expect(screen.queryByTestId('event-signup-error')).toBeNull();
    expect(screen.queryByTestId('signup-friend-id-not-found-hint')).toBeNull();
  });

  it('turns a refused read-only stored ID into the editable field with the error', async () => {
    h.signup.mockRejectedValue(notFound);
    renderModal({ steamAccountId: 123 });
    expect(
      screen.getByTestId('signup-prefilled-summary-friend-id'),
    ).toBeInTheDocument();
    await submit();

    expect(await screen.findByText(NOT_FOUND)).toBeInTheDocument();
    expect(screen.getByTestId('signup-friend-id')).toHaveValue('123');
    expect(
      screen.queryByTestId('signup-prefilled-summary-friend-id'),
    ).toBeNull();
    expect(screen.queryByTestId('signup-friend-id-not-found-hint')).toBeNull();
    expect(screen.queryByTestId('event-signup-error')).toBeNull();
  });

  it('shows a rate-limit refusal in the generic alert', async () => {
    h.signup.mockRejectedValue(
      refusal(429, {
        error: 'Too many Friend ID checks. Try again later.',
        code: 'steam_lookup_rate_limited',
        field: 'steam_account_id',
      }),
    );
    renderModal({ steamAccountId: 123 });
    await submit();

    expect(await screen.findByTestId('event-signup-error')).toHaveTextContent(
      'Too many Friend ID checks. Try again later.',
    );
    expect(
      screen.getByTestId('signup-prefilled-summary-friend-id'),
    ).toBeInTheDocument();
  });

  it('asks for a Friend ID on require_profile_complete events', () => {
    renderModal({
      overrides: { require_steam_id: false, require_profile_complete: true },
    });
    expect(screen.getByTestId('signup-friend-id')).toBeInTheDocument();
  });

  it('links a stored ID to the profile editor', () => {
    renderModal({ steamAccountId: 123 });
    const stored = screen.getByTestId('signup-prefilled-summary-friend-id');
    const link = within(stored).getByRole('link', {
      name: 'Change it from your profile',
    });
    expect(link).toHaveAttribute('href', '/user/7?edit=true');
  });

  it('names the verifier for a verified ID', () => {
    setUser({
      steam_account_verified: true,
      steam_account_verified_org_name: 'Org A',
    });
    renderModal({ steamAccountId: 123 });
    const stored = screen.getByTestId('signup-prefilled-summary-friend-id');
    expect(stored).toHaveTextContent(
      'Verified by Org A, contact them to change it',
    );
    expect(within(stored).queryByRole('link')).toBeNull();
  });
});
