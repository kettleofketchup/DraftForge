import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { toast } from 'sonner';
import { getEvent } from '~/components/api/api';
import type { EventType } from '~/components/events/schemas';
import { forViewer, invalidateEventLists } from '~/hooks/useEvent';
import { preloadEditEventModal } from './LazyEventModals';

export interface EventEditor {
  /** A snapshot: the form resets whenever its event object changes. */
  editing: EventType | null;
  loadingId: number | null;
  edit: (eventId: number, viewerPk: number) => Promise<void>;
  /** Abandons an event that is still loading. */
  cancel: () => void;
  close: () => void;
}

export function useEventEditor(): EventEditor {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<EventType | null>(null);
  const [loadingId, setLoadingId] = useState<number | null>(null);
  const request = useRef<{ eventId: number } | null>(null);

  const cancel = () => {
    request.current = null;
    setLoadingId(null);
  };

  const edit = async (eventId: number, viewerPk: number) => {
    if (request.current?.eventId === eventId) return;
    const current = { eventId };
    request.current = current;
    setLoadingId(eventId);
    preloadEditEventModal();
    try {
      const event = await queryClient.fetchQuery({
        queryKey: ['event', eventId],
        queryFn: () => getEvent(eventId),
        staleTime: 0,
      });
      if (request.current !== current) return;
      setEditing(forViewer(event, viewerPk));
    } catch {
      if (request.current !== current) return;
      toast.error("Couldn't load the event.");
      void invalidateEventLists(queryClient);
    }
    cancel();
  };

  return { editing, loadingId, edit, cancel, close: () => setEditing(null) };
}
