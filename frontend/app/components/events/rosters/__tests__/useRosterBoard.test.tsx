// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));

import type { RosterView } from '~/components/events/rosters.generated';
import { rosterBoardKey, useRosterBoard } from '../useRosterBoard';
import { useStaffRosterSeats } from '../useRosterSeats';

const heldSeat = {
  id: 11,
  kind: 'held' as const,
  label: 'Sponsor',
  role_id: '',
  role_name: '',
  role_color: 0,
  signup: null,
  held_for_discord_id: '123',
  held_for_note: 'kept for sponsor',
};

const view: RosterView = {
  rosters: [
    {
      id: 1,
      key: 'main',
      name: 'Sign Ups',
      capacity: 10,
      special_seats: 1,
      general_capacity: 9,
      open_seats: 4,
      main: [],
      fill: [],
      seats: [],
      held: [heldSeat],
    },
  ],
  awaiting_sort: [],
  out_of_range: [],
};

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

describe('useRosterBoard', () => {
  beforeEach(() => {
    get.mockReset();
  });

  it('fetches the roster view under the signup query key', async () => {
    get.mockResolvedValue({ data: view });
    const { client, wrapper } = setup();
    const { result } = renderHook(() => useRosterBoard(7), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(get).toHaveBeenCalledWith('/events/7/rosters/');
    expect(result.current.data?.rosters[0].key).toBe('main');
    expect(rosterBoardKey(7)).toEqual(['event-signups', 7, 'rosters']);
    expect(client.getQueryData(['event-signups', 7, 'rosters'])).toEqual(view);
  });

  it('errors on a payload missing awaiting_sort', async () => {
    const { awaiting_sort: _omit, ...bad } = view;
    get.mockResolvedValue({ data: bad });
    const { wrapper } = setup();
    const { result } = renderHook(() => useRosterBoard(7), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
  });

  it('does not fetch while disabled', () => {
    const { wrapper } = setup();
    renderHook(() => useRosterBoard(7, { enabled: false }), { wrapper });
    expect(get).not.toHaveBeenCalled();
  });

  it('refetches when the event signup prefix is invalidated', async () => {
    get.mockResolvedValue({ data: view });
    const { client, wrapper } = setup();
    const { result } = renderHook(() => useRosterBoard(7), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await client.invalidateQueries({ queryKey: ['event-signups', 7] });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });
});

describe('useStaffRosterSeats', () => {
  beforeEach(() => {
    get.mockReset();
  });

  it('selects seat fields from the shared board query', async () => {
    get.mockResolvedValue({ data: view });
    const { client, wrapper } = setup();
    const { result } = renderHook(() => useStaffRosterSeats(7, true), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({
      rosters: [
        {
          id: 1,
          key: 'main',
          name: 'Sign Ups',
          open_seats: 4,
          seats: [],
          held: [heldSeat],
        },
      ],
    });
    expect(client.getQueryData(rosterBoardKey(7))).toEqual(view);
  });

  it('does not fetch while disabled', () => {
    const { wrapper } = setup();
    renderHook(() => useStaffRosterSeats(7, false), { wrapper });
    expect(get).not.toHaveBeenCalled();
  });
});
