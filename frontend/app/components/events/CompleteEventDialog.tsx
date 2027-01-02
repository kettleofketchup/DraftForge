import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import type { EventType } from './schemas';

interface CompleteEventDialogProps {
  event: Pick<EventType, 'name'>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  showPointsNote: boolean;
  isLoading: boolean;
  onConfirm: () => void | Promise<void>;
}

export function CompleteEventDialog({
  event,
  open,
  onOpenChange,
  showPointsNote,
  isLoading,
  onConfirm,
}: CompleteEventDialogProps) {
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Complete Event"
      description={
        showPointsNote
          ? `Mark "${event.name}" as completed? Host and helper points are awarded when it completes.`
          : `Mark "${event.name}" as completed?`
      }
      confirmLabel="Complete Event"
      isLoading={isLoading}
      onConfirm={onConfirm}
      confirmTestId="event-complete-dialog-confirm"
    />
  );
}
