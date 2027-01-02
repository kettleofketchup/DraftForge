import { afterEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { getManagedEvents } from '../api';
import { managedEvent, managedEvents } from './fixtures';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));

afterEach(() => get.mockReset());

describe('getManagedEvents', () => {
  it('returns the parsed body', async () => {
    const body = managedEvents();
    get.mockResolvedValue({ data: body });

    await expect(getManagedEvents()).resolves.toEqual(body);
    expect(get).toHaveBeenCalledWith('/events/managed/');
  });

  it('rejects an event that is no longer active', async () => {
    get.mockResolvedValue({
      data: {
        ...managedEvents(),
        events: [{ ...managedEvent(), state: 'completed' }],
      },
    });

    await expect(getManagedEvents()).rejects.toBeInstanceOf(ZodError);
  });

  it('rejects a body without the viewer', async () => {
    const { viewer_pk: _viewer, ...body } = managedEvents();
    get.mockResolvedValue({ data: body });

    await expect(getManagedEvents()).rejects.toBeInstanceOf(ZodError);
  });
});
