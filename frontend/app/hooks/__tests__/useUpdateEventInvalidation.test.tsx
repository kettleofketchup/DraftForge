// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventType } from '~/components/events/schemas';

const api = vi.hoisted(() => ({ updateEvent: vi.fn() }));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  ...api,
}));

import { useUpdateEventMutation } from '../useEvent';

const EVENT = 7;
const event = { pk: EVENT, organization: 3 } as unknown as EventType;

describe('useUpdateEventMutation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.updateEvent.mockResolvedValue(event);
  });

  it('refreshes the signup list and roster board after a settings save', async () => {
    const client = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    client.setQueryData(['event-signups', EVENT], []);
    client.setQueryData(['event-signups', EVENT, 'rosters'], {});
    client.setQueryData(['event-signups', 8], []);
    const spy = vi.spyOn(client, 'invalidateQueries');
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useUpdateEventMutation(EVENT), {
      wrapper,
    });
    await act(() => result.current.mutateAsync({ max_players: 20 } as never));
    expect(spy).toHaveBeenCalledWith({ queryKey: ['event-signups', EVENT] });
    const invalid = (key: readonly unknown[]) =>
      client.getQueryState(key)?.isInvalidated ?? false;
    expect(invalid(['event-signups', EVENT])).toBe(true);
    expect(invalid(['event-signups', EVENT, 'rosters'])).toBe(true);
    expect(invalid(['event-signups', 8])).toBe(false);
  });
});
