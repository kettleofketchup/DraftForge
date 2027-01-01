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
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import type { EventSignupType } from '~/components/events/schemas';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

const h = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  approve: vi.fn(),
  approved: [] as boolean[],
}));

vi.mock('sonner', () => ({
  toast: { success: h.toastSuccess, error: h.toastError },
}));
vi.mock('~/features/conduct', () => ({ ConductBadge: () => null }));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `user_${pk}`, nickname: `Nick${pk}` })),
}));
vi.mock('~/components/events/MmrApprovalModal', () => ({
  MmrApprovalModal: ({
    open,
    signup,
    onApprove,
  }: {
    open: boolean;
    signup: EventSignupType | null;
    onApprove: (id: number, mmr: number, reason: string) => Promise<boolean>;
  }) =>
    open && signup ? (
      <button
        type="button"
        data-testid="fake-mmr-approve"
        onClick={() =>
          void onApprove(signup.id, 3000, 'checked').then((ok) =>
            h.approved.push(ok),
          )
        }
      />
    ) : null,
}));
vi.mock('~/components/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/user')>()),
  UserEventStrip: ({
    actionSlot,
    ...rest
  }: {
    actionSlot?: ReactNode;
    'data-testid'?: string;
  }) => <div data-testid={rest['data-testid']}>{actionSlot}</div>,
}));

const signupActions = new Proxy(
  {},
  {
    get: (_t, key) =>
      key === 'approve'
        ? { mutate: vi.fn(), mutateAsync: h.approve, isPending: false }
        : { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false },
  },
) as unknown as ReturnType<typeof useSignupActionMutations>;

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

const row = {
  id: 7,
  event: 1,
  user: 107,
  username: 'user_107',
  nickname: 'Ana',
  status: 'rsvp',
  org_user_mmr: null,
  unmet_requirements: [],
  eligibility_reasons: [],
} as unknown as EventSignupType;

function renderTab() {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <EventSignupsTab
            signups={[row]}
            isAdmin
            signupActions={signupActions}
            eventId={1}
            orgId={1}
            state="signups_open"
            currentUserId={1}
            staffReasonPolicy={undefined}
          />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByTestId('approve-signup-7'));
  fireEvent.click(screen.getByTestId('fake-mmr-approve'));
  return { invalidate };
}

const orgUsersInvalidated = (
  invalidate: ReturnType<typeof renderTab>['invalidate'],
) =>
  invalidate.mock.calls.some(
    ([filters]) =>
      JSON.stringify(filters?.queryKey) === JSON.stringify(orgUsersQueryKey(1)),
  );

afterEach(() => {
  cleanup();
  resetGameType();
  vi.clearAllMocks();
  h.approve.mockReset();
  h.approved = [];
});

describe('EventSignupsTab approve override', () => {
  it('opens the override dialog with the entered reason and toasts only after confirm', async () => {
    h.approve
      .mockRejectedValueOnce(overrideRequired())
      .mockResolvedValueOnce({});
    const { invalidate } = renderTab();

    const reason = await screen.findByTestId('override-reason');
    expect(reason).toHaveValue('checked');
    expect(screen.getByTestId('override-warning-dialog')).toHaveTextContent(
      'approving',
    );
    expect(h.approve).toHaveBeenCalledExactlyOnceWith({
      id: 7,
      mmr: 3000,
      reason: 'checked',
    });
    expect(h.toastSuccess).not.toHaveBeenCalled();
    expect(orgUsersInvalidated(invalidate)).toBe(false);

    await act(async () => {
      fireEvent.click(screen.getByTestId('override-confirm'));
    });

    await waitFor(() => expect(h.approved).toEqual([true]));
    expect(h.approve).toHaveBeenLastCalledWith({
      id: 7,
      mmr: 3000,
      reason: 'checked',
      acknowledged_codes: ['gate_outside'],
    });
    expect(h.toastSuccess).toHaveBeenCalledOnce();
    expect(orgUsersInvalidated(invalidate)).toBe(true);
    expect(h.toastError).not.toHaveBeenCalled();
  });

  it('cancelling the override is quiet and does not approve', async () => {
    h.approve.mockRejectedValueOnce(overrideRequired());
    const { invalidate } = renderTab();

    await screen.findByTestId('override-reason');
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }));

    await waitFor(() => expect(h.approved).toEqual([false]));
    expect(h.approve).toHaveBeenCalledOnce();
    expect(h.toastSuccess).not.toHaveBeenCalled();
    expect(h.toastError).not.toHaveBeenCalled();
    expect(orgUsersInvalidated(invalidate)).toBe(false);
    expect(screen.queryByTestId('override-warning-dialog')).toBeNull();
  });
});
