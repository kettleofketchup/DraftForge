import { toast } from 'sonner';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { runCompleteEvent } from '../completeEvent';
import type { EventType } from '../schemas';

const logger = vi.hoisted(() => ({ warn: vi.fn(), error: vi.fn() }));
vi.mock('~/lib/logger', () => ({ getLogger: () => logger }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const rejectsWith = (response: { status: number; data?: unknown }) => ({
  mutateAsync: vi.fn().mockRejectedValue({ response }),
});

beforeEach(() => vi.clearAllMocks());

describe('runCompleteEvent', () => {
  it('toasts and returns the completed event', async () => {
    const event = { id: 7, state: 'completed' } as EventType;
    const mutateAsync = vi.fn().mockResolvedValue(event);

    await expect(runCompleteEvent({ mutateAsync }, 7)).resolves.toBe(event);
    expect(toast.success).toHaveBeenCalledWith('Event completed');
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('shows the API message for a refusal and logs a warning', async () => {
    const mutation = rejectsWith({ status: 400, data: { error: 'x' } });

    await expect(runCompleteEvent(mutation, 7)).resolves.toBeNull();
    expect(toast.error).toHaveBeenCalledWith('x');
    expect(logger.warn).toHaveBeenCalledWith('event_complete_failed', {
      eventId: 7,
      status: 400,
      error: 'x',
    });
    expect(logger.error).not.toHaveBeenCalled();
  });

  it('falls back to a generic message and logs an error for a 500', async () => {
    await expect(
      runCompleteEvent(rejectsWith({ status: 500 }), 7),
    ).resolves.toBeNull();
    expect(toast.error).toHaveBeenCalledWith('Failed to complete event');
    expect(logger.error).toHaveBeenCalledWith('event_complete_failed', {
      eventId: 7,
      status: 500,
      error: undefined,
    });
    expect(logger.warn).not.toHaveBeenCalled();
  });
});
