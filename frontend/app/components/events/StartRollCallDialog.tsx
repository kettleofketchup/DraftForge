import { useNavigate } from 'react-router';
import { toast } from 'sonner';

import { ConfirmDialog } from '~/components/ui/dialogs/ConfirmDialog';
import type { EventType } from './schemas';

interface StartRollCallDialogProps {
  event: Pick<EventType, 'id' | 'name'>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  isLoading?: boolean;
  startRollCall: { mutateAsync: () => Promise<EventType> };
  /** Runs before navigation. */
  onStarted?: (event: EventType) => void;
  onFailed?: () => void;
}

export function StartRollCallDialog({
  event,
  open,
  onOpenChange,
  isLoading,
  startRollCall,
  onStarted,
  onFailed,
}: StartRollCallDialogProps) {
  const navigate = useNavigate();

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Start Roll Call"
      description={`Freeze signups and begin roll call for "${event.name}"? Players will need to be confirmed before the tournament can start.`}
      confirmLabel="Start Roll Call"
      isLoading={isLoading}
      onConfirm={async () => {
        try {
          const started = await startRollCall.mutateAsync();
          toast.success('Roll call started');
          onStarted?.(started);
          void navigate(`/rollcall/${event.id}`);
        } catch {
          toast.error('Failed to start roll call');
          onFailed?.();
        }
      }}
      confirmTestId="event-rollcall-dialog-confirm"
    />
  );
}
