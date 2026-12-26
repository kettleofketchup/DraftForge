// @vitest-environment jsdom
import { QueryClient } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  getEvent: vi.fn(),
  queryClient: undefined as unknown as QueryClient,
}));
vi.mock('~/root', () => ({
  get queryClient() {
    return h.queryClient;
  },
}));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getEvent: h.getEvent,
}));

vi.mock('~/theme/warm', () => ({
  warmOrgTheme: () => Promise.resolve(),
}));

import { clientLoader as eventLoader } from '../event';
import { clientLoader as rollCallLoader } from '../rollcall';

const args = { params: { eventId: '7' } } as unknown as Parameters<
  typeof eventLoader
>[0] &
  Parameters<typeof rollCallLoader>[0];

describe.each([
  ['event', eventLoader],
  ['roll call', rollCallLoader],
])('%s clientLoader', (_name, clientLoader) => {
  beforeEach(() => {
    h.getEvent.mockReset();
    h.queryClient = new QueryClient();
  });

  it('replaces an older cached event', async () => {
    h.queryClient.setQueryData(['event', 7], { id: 7, organization: 1 });
    const event = { id: 7, organization: 2 };
    h.getEvent.mockResolvedValue(event);
    await expect(clientLoader(args)).resolves.toEqual({ event });
    expect(h.queryClient.getQueryData(['event', 7])).toEqual(event);
  });

  it('keeps the cached event when the request fails', async () => {
    const cached = { id: 7, organization: 1 };
    h.queryClient.setQueryData(['event', 7], cached);
    h.getEvent.mockRejectedValue(new Error('nope'));
    await expect(clientLoader(args)).resolves.toEqual({ event: null });
    expect(h.queryClient.getQueryData(['event', 7])).toBe(cached);
  });
});
