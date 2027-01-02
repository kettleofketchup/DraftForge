// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import { RosterSeatsPanel } from '../RosterSeatsPanel';

const h = vi.hoisted(() => ({
  grant: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: { success: h.toastSuccess, error: h.toastError },
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  grantRosterSeat: h.grant,
}));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `user_${pk}`, nickname: `Nick${pk}` })),
}));

const CAPTAIN = {
  id: 3,
  kind: 'captain' as const,
  label: '',
  role_id: '',
  fill_mode: 'staff_grant' as const,
  maybe_allowed: false,
  held_for_discord_id: '',
  held_for_note: '',
  signup: null,
  granted_by: null,
  granted_at: null,
};

const rosters = [
  { id: 10, key: 'main', name: 'Main', order: 0, seats: [CAPTAIN] },
] as unknown as EventRosterOut[];

function row(
  id: number,
  status: string,
  commitment: 'main' | 'maybe' = 'main',
): EventSignupType {
  return {
    id,
    user: id + 100,
    username: `user_${id + 100}`,
    status,
    commitment,
  } as unknown as EventSignupType;
}

function overrideRequired(): AxiosError {
  return new AxiosError('fail', 'ERR_BAD_REQUEST', undefined, undefined, {
    status: 409,
    statusText: '',
    data: {
      code: 'override_required',
      blocked: false,
      violations: [
        {
          code: 'maybe_special_seat',
          rule: 'maybe-no-special-seat',
          category: 'seating',
          message: 'Maybe members do not take this seat',
          blocking: false,
          params: {},
        },
      ],
    },
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

function renderPanel(signups: EventSignupType[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <RosterSeatsPanel
            eventId={1}
            rosters={rosters}
            signups={signups}
            canChange
          />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByTestId('roster-seat-grant-3'));
}

async function pickAndGrant(pk: number, reason: string) {
  fireEvent.click(screen.getByTestId(`grant-seat-option-${pk}`));
  fireEvent.change(screen.getByTestId('grant-seat-reason'), {
    target: { value: reason },
  });
  await waitFor(() =>
    expect(screen.getByTestId('grant-seat-confirm')).toBeEnabled(),
  );
  await act(async () => {
    fireEvent.click(screen.getByTestId('grant-seat-confirm'));
  });
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  h.grant.mockReset();
});

describe('RosterSeatsPanel grant override', () => {
  it('lists Maybe members for a non-Maybe seat, marked Maybe', () => {
    renderPanel([
      row(1, 'approved'),
      row(2, 'tentative'),
      row(3, 'waitlisted', 'maybe'),
      row(4, 'cancelled', 'maybe'),
    ]);
    expect(screen.getByTestId('grant-seat-option-101')).toBeTruthy();
    expect(screen.queryByTestId('grant-seat-maybe-101')).toBeNull();
    expect(screen.getByTestId('grant-seat-maybe-102')).toHaveTextContent(
      'Maybe',
    );
    expect(screen.getByTestId('grant-seat-maybe-103')).toHaveTextContent(
      'Maybe',
    );
    expect(screen.queryByTestId('grant-seat-option-104')).toBeNull();
  });

  it('opens the override dialog on 409 and resends the acknowledged codes', async () => {
    h.grant.mockRejectedValueOnce(overrideRequired()).mockResolvedValueOnce({});
    renderPanel([row(2, 'tentative')]);
    await pickAndGrant(102, 'Captain pick');

    expect(await screen.findByTestId('override-reason')).toHaveValue(
      'Captain pick',
    );
    expect(screen.getByTestId('override-warning-dialog')).toHaveTextContent(
      'seating Nick102',
    );
    expect(h.grant).toHaveBeenCalledExactlyOnceWith(3, {
      signup_id: 2,
      reason: 'Captain pick',
    });

    await act(async () => {
      fireEvent.click(screen.getByTestId('override-confirm'));
    });
    await waitFor(() => expect(h.toastSuccess).toHaveBeenCalledOnce());
    expect(h.grant).toHaveBeenLastCalledWith(3, {
      signup_id: 2,
      reason: 'Captain pick',
      acknowledged_codes: ['maybe_special_seat'],
    });
    expect(h.toastError).not.toHaveBeenCalled();
  });

  it('does not prefill a grant reason over 500 characters, and cancel is quiet', async () => {
    h.grant.mockRejectedValueOnce(overrideRequired());
    renderPanel([row(2, 'tentative')]);
    await pickAndGrant(102, 'x'.repeat(501));

    expect(await screen.findByTestId('override-reason')).toHaveValue('');
    fireEvent.click(screen.getByRole('button', { name: /^cancel$/i }));
    await waitFor(() =>
      expect(screen.queryByTestId('override-warning-dialog')).toBeNull(),
    );
    expect(h.grant).toHaveBeenCalledOnce();
    expect(h.toastError).not.toHaveBeenCalled();
    expect(h.toastSuccess).not.toHaveBeenCalled();
    expect(screen.getByTestId('grant-seat-dialog')).toBeTruthy();
  });
});
