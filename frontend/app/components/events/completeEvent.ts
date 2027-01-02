import { toast } from 'sonner';

import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import type { EventType } from './schemas';

const log = getLogger('completeEvent');

/** Resolves null on failure; never rejects. */
export async function runCompleteEvent(
  completeEvent: { mutateAsync: () => Promise<EventType> },
  eventId: number,
): Promise<EventType | null> {
  try {
    const completed = await completeEvent.mutateAsync();
    toast.success('Event completed');
    return completed;
  } catch (err: unknown) {
    const status = (err as { response?: { status?: number } })?.response
      ?.status;
    const error = extractApiError(err);
    const context = { eventId, status, error };
    if (status != null && status >= 400 && status < 500) {
      log.warn('event_complete_failed', context);
    } else {
      log.error('event_complete_failed', context);
    }
    toast.error(error || 'Failed to complete event');
    return null;
  }
}
