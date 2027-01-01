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
import { useState } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { OverrideWarningDialog } from '~/components/events/OverrideWarningDialog';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { OverrideCancelledError } from '~/components/events/useOverridePromise';
import {
  type PlaceSignup,
  usePlaceSignup,
} from '~/components/events/usePlaceSignup';
import type { PlaceSignupVars } from '~/hooks/useEvent';
import { SortSignupDialog } from '../SortSignupDialog';

const h = vi.hoisted(() => ({
  seats: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: { success: h.toastSuccess, error: h.toastError },
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getStaffRosterSeats: h.seats,
}));

const gate = (min: number | null, max: number | null) => ({
  metric: 'dota_mmr_reported',
  unit: '',
  min,
  max,
  band_size: 200,
  band_count: 2,
  on_missing: 'out_of_range',
});

const rosters = [
  { id: 10, key: 'upper', name: 'Upper', order: 0, gates: [gate(3000, 3400)] },
  { id: 20, key: 'lower', name: 'Lower', order: 1, gates: [gate(null, 3200)] },
] as unknown as EventRosterOut[];

const seatView = (
  id: number,
  key: string,
  name: string,
  open: number | null,
) => ({
  id,
  key,
  name,
  capacity: open == null ? null : 2,
  general_capacity: open == null ? null : 2,
  open_seats: open,
  seats: [],
  held: [],
});

const signup = {
  id: 7,
  event: 1,
  user: 107,
  username: 'ana',
  nickname: 'Ana',
  status: 'waitlisted',
  placement: 'awaiting_sort',
  roster: null,
} as unknown as EventSignupType;

function placed(placement: 'main' | 'fill', roster: number): EventSignupType {
  return { ...signup, placement, roster } as unknown as EventSignupType;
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
          code: 'over_capacity',
          rule: 'capacity',
          category: 'seating',
          message: 'Lower is full (2 of 2); this seats a 3rd player',
          blocking: false,
          params: {},
        },
      ],
    },
    headers: {},
    config: { headers: new AxiosHeaders() },
  });
}

function wrap(node: React.ReactNode) {
  return (
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>
  );
}

function renderDialog({
  place = vi.fn(),
  reasonMode = 'optional' as const,
  onOpenChange = vi.fn(),
}: {
  place?: PlaceSignup['place'];
  reasonMode?: 'required' | 'optional';
  onOpenChange?: (open: boolean) => void;
} = {}) {
  render(
    wrap(
      <SortSignupDialog
        signup={signup}
        name="Ana"
        rosters={rosters}
        open
        onOpenChange={onOpenChange}
        place={place}
        reasonMode={reasonMode}
      />,
    ),
  );
  return { place, onOpenChange };
}

function seatsResponse(upperOpen: number | null = 1, lowerOpen = 0) {
  h.seats.mockResolvedValue({
    rosters: [
      seatView(10, 'upper', 'Upper', upperOpen),
      seatView(20, 'lower', 'Lower', lowerOpen),
    ],
  });
}

async function pick(key: string) {
  await waitFor(() =>
    expect(screen.getByTestId('sort-roster-open-lower')).toHaveTextContent(
      /open|Full|limit/,
    ),
  );
  fireEvent.click(screen.getByTestId(`sort-roster-option-${key}`));
}

async function confirm() {
  await waitFor(() => expect(screen.getByTestId('sort-confirm')).toBeEnabled());
  await act(async () => {
    fireEvent.click(screen.getByTestId('sort-confirm'));
  });
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  h.seats.mockReset();
});

describe('SortSignupDialog', () => {
  it('lists each roster with its gate and open seats', async () => {
    seatsResponse(1, 0);
    renderDialog();
    expect(screen.getByTestId('sort-signup-dialog')).toHaveTextContent(
      'Sort Ana onto a roster',
    );
    await waitFor(() =>
      expect(screen.getByTestId('sort-roster-open-upper')).toHaveTextContent(
        '1 of 2 open',
      ),
    );
    expect(screen.getByTestId('sort-roster-open-lower')).toHaveTextContent(
      'Full (2 of 2)',
    );
    expect(
      screen.getByTestId('sort-roster-option-upper').parentElement,
    ).toHaveTextContent('3,000–3,400');
    expect(
      screen.getByTestId('sort-roster-option-lower').parentElement,
    ).toHaveTextContent('up to 3,200');
  });

  it('shows no seat limit for a roster without capacity', async () => {
    seatsResponse(null, 0);
    renderDialog();
    await waitFor(() =>
      expect(screen.getByTestId('sort-roster-open-upper')).toHaveTextContent(
        'No seat limit',
      ),
    );
  });

  it('offers Seat over capacity only for a full roster', async () => {
    seatsResponse(1, 0);
    renderDialog();
    await pick('upper');
    expect(screen.queryByTestId('sort-force-main')).toBeNull();
    await pick('lower');
    expect(screen.getByTestId('sort-force-main')).toBeTruthy();
    expect(screen.getByTestId('sort-signup-dialog')).toHaveTextContent(
      "Lower is full. Without this, Ana joins Lower's Waitlist in sign-up order.",
    );
    fireEvent.click(screen.getByTestId('sort-force-main'));
    expect(screen.getByTestId('sort-signup-dialog')).not.toHaveTextContent(
      'Without this',
    );
  });

  it('requires a reason under the required policy', async () => {
    seatsResponse();
    renderDialog({ reasonMode: 'required' });
    await pick('upper');
    expect(screen.getByTestId('sort-confirm')).toBeDisabled();
    fireEvent.change(screen.getByTestId('sort-reason'), {
      target: { value: 'Captain asked' },
    });
    await waitFor(() =>
      expect(screen.getByTestId('sort-confirm')).toBeEnabled(),
    );
  });

  it('does not require a reason under an optional policy', async () => {
    seatsResponse();
    renderDialog();
    await pick('upper');
    await waitFor(() =>
      expect(screen.getByTestId('sort-confirm')).toBeEnabled(),
    );
  });

  it('places on main with force and toasts the seat', async () => {
    seatsResponse(1, 0);
    const place = vi.fn().mockResolvedValue(placed('main', 20));
    const { onOpenChange } = renderDialog({ place });
    await pick('lower');
    fireEvent.click(screen.getByTestId('sort-force-main'));
    fireEvent.change(screen.getByTestId('sort-reason'), {
      target: { value: 'Captain asked' },
    });
    await confirm();
    expect(place).toHaveBeenCalledExactlyOnceWith(
      { id: 7, name: 'Ana' },
      { roster_key: 'lower', list: 'main', force_main: true },
      'Captain asked',
    );
    expect(h.toastSuccess).toHaveBeenCalledWith('Ana seated on Lower');
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('drops force when the chosen roster has an open seat', async () => {
    seatsResponse(1, 0);
    const place = vi.fn().mockResolvedValue(placed('main', 10));
    renderDialog({ place });
    await pick('lower');
    fireEvent.click(screen.getByTestId('sort-force-main'));
    await pick('upper');
    await confirm();
    expect(place).toHaveBeenCalledWith(
      { id: 7, name: 'Ana' },
      { roster_key: 'upper', list: 'main', force_main: false },
      undefined,
    );
  });

  it("toasts a Waitlist place when the member lands on the roster's fill list", async () => {
    seatsResponse(1, 0);
    const place = vi.fn().mockResolvedValue(placed('fill', 20));
    renderDialog({ place });
    await pick('lower');
    await confirm();
    expect(h.toastSuccess).toHaveBeenCalledWith(
      "Ana added to Lower's Waitlist",
    );
  });

  it('keeps the dialog open with its values when place() rejects', async () => {
    seatsResponse(1, 0);
    const place = vi.fn().mockRejectedValue({
      response: { data: { error: 'Seat not on this roster.' } },
    });
    const { onOpenChange } = renderDialog({ place });
    await pick('lower');
    fireEvent.change(screen.getByTestId('sort-reason'), {
      target: { value: 'Captain asked' },
    });
    await confirm();
    expect(h.toastError).toHaveBeenCalledWith('Seat not on this roster.');
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
    expect(screen.getByTestId('sort-reason')).toHaveValue('Captain asked');
    expect(screen.getByTestId('sort-roster-option-lower')).toHaveAttribute(
      'data-state',
      'checked',
    );
  });

  it('stays open with no toast when the override is cancelled', async () => {
    seatsResponse(1, 0);
    const place = vi.fn().mockRejectedValue(new OverrideCancelledError());
    const { onOpenChange } = renderDialog({ place });
    await pick('lower');
    await confirm();
    expect(h.toastError).not.toHaveBeenCalled();
    expect(h.toastSuccess).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
    expect(screen.getByTestId('sort-signup-dialog')).toBeTruthy();
  });
});

function Harness({
  mutate,
}: {
  mutate: (vars: PlaceSignupVars) => Promise<EventSignupType>;
}) {
  const placement = usePlaceSignup(mutate);
  const [open, setOpen] = useState(true);
  return (
    <>
      <SortSignupDialog
        signup={signup}
        name="Ana"
        rosters={rosters}
        open={open}
        onOpenChange={setOpen}
        place={placement.place}
        reasonMode="optional"
      />
      <OverrideWarningDialog {...placement.dialogProps} organization={null} />
    </>
  );
}

describe('SortSignupDialog with usePlaceSignup', () => {
  it('opens the override dialog on 409, needs a reason, then resends the codes', async () => {
    seatsResponse(1, 0);
    const mutate = vi
      .fn()
      .mockRejectedValueOnce(overrideRequired())
      .mockResolvedValueOnce(placed('main', 20));
    render(wrap(<Harness mutate={mutate} />));
    await pick('lower');
    fireEvent.click(screen.getByTestId('sort-force-main'));
    await confirm();

    expect(
      await screen.findByTestId('override-warning-dialog'),
    ).toHaveTextContent('placing Ana');
    expect(mutate).toHaveBeenCalledExactlyOnceWith({
      id: 7,
      body: { roster_key: 'lower', list: 'main', force_main: true },
    });

    await act(async () => {
      fireEvent.click(screen.getByTestId('override-confirm'));
    });
    expect(mutate).toHaveBeenCalledOnce();

    fireEvent.change(screen.getByTestId('override-reason'), {
      target: { value: 'Captain asked' },
    });
    await act(async () => {
      fireEvent.click(screen.getByTestId('override-confirm'));
    });
    await waitFor(() =>
      expect(h.toastSuccess).toHaveBeenCalledWith('Ana seated on Lower'),
    );
    expect(mutate).toHaveBeenLastCalledWith({
      id: 7,
      body: {
        roster_key: 'lower',
        list: 'main',
        force_main: true,
        reason: 'Captain asked',
        acknowledged_codes: ['over_capacity'],
      },
    });
    await waitFor(() =>
      expect(screen.queryByTestId('sort-signup-dialog')).toBeNull(),
    );
  });
});
