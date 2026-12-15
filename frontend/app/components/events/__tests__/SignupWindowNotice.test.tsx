// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, renderHook, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import type { EligibilityReason } from '../schemas';
import {
  ownSignupOpening,
  SignupWindowNotice,
  useOwnSignupOpening,
} from '../SignupWindowNotice';

const { getEventEligibility } = vi.hoisted(() => ({
  getEventEligibility: vi.fn(),
}));
vi.mock('~/components/api/api', () => ({ getEventEligibility }));

const now = new Date('2026-12-15T12:00:00Z');

function reason(
  code: string,
  fixes: { kind: string; available_at: string | null }[],
): EligibilityReason {
  const full = fixes.map((f) => ({
    url: null,
    label: null,
    channel_id: null,
    user_id: null,
    discord_user_id: null,
    ...f,
  }));
  return {
    code,
    severity: 'block',
    rule: 'signup-window',
    message: 'Not yet',
    fix: full[0] ?? null,
    fixes: full,
    params: {},
  };
}

describe('ownSignupOpening', () => {
  it('reads a future WAIT_UNTIL time', () => {
    expect(
      ownSignupOpening(
        [
          reason('signup_window_not_open', [
            { kind: 'wait_until', available_at: '2026-12-15T14:00:00Z' },
          ]),
        ],
        now,
      ),
    ).toEqual(new Date('2026-12-15T14:00:00Z'));
  });

  it('ignores past times, other fixes and reasons without a time', () => {
    expect(
      ownSignupOpening(
        [
          reason('signup_window_not_open', [
            { kind: 'wait_until', available_at: '2026-12-15T11:00:00Z' },
          ]),
          reason('steam_id_missing', [
            { kind: 'link_steam', available_at: null },
          ]),
          reason('event_not_accepting_signups', [
            { kind: 'wait_until', available_at: null },
          ]),
        ],
        now,
      ),
    ).toBeNull();
  });
});

describe('SignupWindowNotice', () => {
  it('says when sign-ups open for the member', () => {
    render(
      <SignupWindowNotice
        opensAt={new Date('2026-12-15T14:00:00Z')}
        now={now}
      />,
    );
    expect(screen.getByTestId('signup-window-notice')).toHaveTextContent(
      'Sign-ups open for you in 2 hours',
    );
  });

  it('renders nothing without a future time', () => {
    const { container } = render(
      <SignupWindowNotice
        opensAt={new Date('2026-12-15T11:00:00Z')}
        now={now}
      />,
    );
    expect(container).toBeEmptyDOMElement();
    render(<SignupWindowNotice opensAt={null} now={now} />);
    expect(screen.queryByTestId('signup-window-notice')).toBeNull();
  });
});

describe('useOwnSignupOpening', () => {
  function wrapper({ children }: { children: ReactNode }) {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  }

  const future = new Date(Date.now() + 3_600_000).toISOString();
  const windowed = { id: 9, staff_signup_lead_minutes: 60 };

  beforeEach(() => {
    getEventEligibility.mockReset();
    getEventEligibility.mockResolvedValue({
      admissible: false,
      has_registered_steam_id: true,
      reasons: [
        reason('signup_window_not_open', [
          { kind: 'wait_until', available_at: future },
        ]),
      ],
    });
    useUserStore.setState({
      currentUser: { pk: 5 } as never,
    });
  });

  it('asks the eligibility endpoint while sign-ups are open', async () => {
    const { result } = renderHook(
      () => useOwnSignupOpening({ ...windowed, state: 'signups_open' }),
      { wrapper },
    );
    await waitFor(() => expect(result.current).toEqual(new Date(future)));
    expect(getEventEligibility).toHaveBeenCalledWith(9, 'main');
  });

  it.each(['roll_call', 'in_progress', 'completed'])(
    'does not ask while the event is %s',
    (state) => {
      const { result } = renderHook(
        () => useOwnSignupOpening({ ...windowed, state }),
        { wrapper },
      );
      expect(result.current).toBeNull();
      expect(getEventEligibility).not.toHaveBeenCalled();
    },
  );

  it('does not ask without rank windows', () => {
    renderHook(
      () =>
        useOwnSignupOpening({
          id: 9,
          state: 'upcoming',
          staff_signup_lead_minutes: null,
          contributor_signup_lead_minutes: 0,
        }),
      { wrapper },
    );
    expect(getEventEligibility).not.toHaveBeenCalled();
  });

  it('does not ask when signed out', () => {
    useUserStore.setState({ currentUser: null as never });
    renderHook(() => useOwnSignupOpening({ ...windowed, state: 'upcoming' }), {
      wrapper,
    });
    expect(getEventEligibility).not.toHaveBeenCalled();
  });
});
