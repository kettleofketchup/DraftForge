import { useQueryClient } from '@tanstack/react-query';
import { runCompleteEvent } from '~/components/events/completeEvent';
import { CompleteEventDialog } from '~/components/events/CompleteEventDialog';
import { StartRollCallDialog } from '~/components/events/StartRollCallDialog';
import { invalidateEventLists, useEventActionMutation } from '~/hooks/useEvent';
import { applyEventToManagedList } from './queries';
import type { ManagedEvent } from './schemas';

export interface PendingConfirm {
  kind: 'start-rollcall' | 'complete';
  event: ManagedEvent;
}

/** Key by kind and event id: the mutations must not change event mid-request. */
export function PendingConfirmation({
  pending: { kind, event },
  open,
  onOpenChange,
  viewerPk,
}: {
  pending: PendingConfirm;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  viewerPk: number;
}) {
  const queryClient = useQueryClient();
  const { startRollCall, completeEvent } = useEventActionMutation(event.id);
  const isPending = startRollCall.isPending || completeEvent.isPending;
  const refresh = () => void invalidateEventLists(queryClient);

  const dialog = {
    event,
    open,
    isLoading: isPending,
    // Escape must not close the dialog while its request runs.
    onOpenChange: (next: boolean) => {
      if (!isPending) onOpenChange(next);
    },
  };

  if (kind === 'start-rollcall') {
    return (
      <StartRollCallDialog
        {...dialog}
        startRollCall={startRollCall}
        onStarted={(started) =>
          applyEventToManagedList(queryClient, viewerPk, started)
        }
        onFailed={refresh}
      />
    );
  }

  return (
    <CompleteEventDialog
      {...dialog}
      showPointsNote={event.completion_awards_points}
      onConfirm={async () => {
        const completed = await runCompleteEvent(completeEvent, event.id);
        if (completed)
          applyEventToManagedList(queryClient, viewerPk, completed);
        else refresh();
      }}
    />
  );
}
