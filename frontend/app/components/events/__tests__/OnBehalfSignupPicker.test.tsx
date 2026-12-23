// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { SearchUserResult } from '~/components/api/api';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';

import { OnBehalfSignupPicker } from '../OnBehalfSignupPicker';
import type { EventSignupType, EventType } from '../schemas';

const h = vi.hoisted(() => ({
  signupForEvent: vi.fn(),
  search: vi.fn(),
  results: [] as unknown[],
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: { success: h.toastSuccess, error: h.toastError },
}));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  signupForEvent: h.signupForEvent,
}));
vi.mock('~/hooks/useUserSearch', () => ({
  useUserSearch: (query: string, opts: unknown) => {
    h.search(query, opts);
    return { term: query, results: h.results, status: 'done', error: null };
  },
}));

const EVENT_ID = 42;
const ORG_ID = 7;
const ME = 11;

function user(pk: number, username: string) {
  return {
    pk,
    username,
    nickname: null,
    avatarUrl: null,
    membership: 'org',
  } as unknown as SearchUserResult;
}

const SAM = user(31, 'Sam');
const LEE = user(41, 'Lee');

const event = {
  id: EVENT_ID,
  name: 'Friday Inhouse',
  organization: ORG_ID,
  allow_on_behalf_signups: true,
} as unknown as EventType;

const leeRow = {
  id: 9,
  event: EVENT_ID,
  user: 41,
  status: 'approved',
} as unknown as EventSignupType;

function setup(
  extra: Partial<Parameters<typeof OnBehalfSignupPicker>[0]> = {},
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <SharedPopoverProvider>
            <OnBehalfSignupPicker
              event={event}
              signups={[leeRow]}
              currentUserPk={ME}
              {...extra}
            />
          </SharedPopoverProvider>
        </TooltipProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

async function pickSam(u: ReturnType<typeof userEvent.setup>) {
  await u.click(screen.getByTestId('on-behalf-signup-open'));
  await u.type(screen.getByTestId('on-behalf-signup-search'), 'sa');
  await u.click(screen.getByTestId('on-behalf-signup-option-31'));
}

describe('OnBehalfSignupPicker', () => {
  beforeEach(() => {
    h.results = [user(ME, 'Me'), SAM, LEE];
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('opens straight away when the Discord link asks for it', async () => {
    const handled = vi.fn();
    setup({ openRequested: true, onOpenRequestHandled: handled });
    expect(await screen.findByTestId('on-behalf-signup-dialog')).toBeVisible();
    expect(handled).toHaveBeenCalledTimes(1);
  });

  it('searches org members only and hides the viewer', async () => {
    const u = userEvent.setup();
    setup();
    await u.click(screen.getByTestId('on-behalf-signup-open'));
    await u.type(screen.getByTestId('on-behalf-signup-search'), 'sa');
    expect(h.search).toHaveBeenLastCalledWith(
      'sa',
      expect.objectContaining({ orgId: ORG_ID, membersOnly: true }),
    );
    expect(screen.queryByTestId(`on-behalf-signup-option-${ME}`)).toBeNull();
    expect(screen.getByTestId('on-behalf-signup-option-31')).toBeVisible();
  });

  it('marks members who already hold a signup', async () => {
    const u = userEvent.setup();
    setup();
    await u.click(screen.getByTestId('on-behalf-signup-open'));
    await u.type(screen.getByTestId('on-behalf-signup-search'), 'le');
    const lee = screen.getByTestId('on-behalf-signup-option-41');
    expect(lee).toHaveAttribute('aria-disabled', 'true');
    expect(lee).toHaveTextContent('already signed up');
  });

  it('signs the picked member up and toasts', async () => {
    h.signupForEvent.mockResolvedValue({ id: 1, status: 'approved' });
    const u = userEvent.setup();
    setup();
    await pickSam(u);
    await u.click(screen.getByTestId('on-behalf-signup-confirm'));
    await waitFor(() =>
      expect(h.signupForEvent).toHaveBeenCalledWith(EVENT_ID, {
        intent: 'rsvp',
        on_behalf_of: 31,
      }),
    );
    await waitFor(() =>
      expect(h.toastSuccess).toHaveBeenCalledWith('Signed up Sam'),
    );
  });

  it("shows the member's reasons when the signup is refused", async () => {
    h.signupForEvent.mockRejectedValue(
      new SignupAdmissionError(
        {
          error: 'Not eligible',
          reasons: [
            {
              code: 'steam_id_missing',
              rule: 'profile',
              message: 'Sam has no Friend ID',
              severity: 'block',
              params: {},
              fixes: [],
            },
          ],
        } as never,
        400,
      ),
    );
    const u = userEvent.setup();
    setup();
    await pickSam(u);
    await u.click(screen.getByTestId('on-behalf-signup-confirm'));
    expect(
      await screen.findByText("We couldn't sign up Sam"),
    ).toBeInTheDocument();
    expect(screen.getByText('Sam has no Friend ID')).toBeInTheDocument();
    expect(h.toastSuccess).not.toHaveBeenCalled();
  });
});
