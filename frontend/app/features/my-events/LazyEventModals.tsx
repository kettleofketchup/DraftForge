import { lazy, Suspense, type ReactNode } from 'react';
import { ErrorBoundary } from 'react-error-boundary';
import { toast } from 'sonner';
import type { EventType } from '~/components/events/schemas';

const loadEditModal = () =>
  import('~/components/events/EditEventModal').then((module) => ({
    default: module.EditEventModal,
  }));
const loadCreateModal = () =>
  import('~/components/events/CreateEventModal').then((module) => ({
    default: module.CreateEventModal,
  }));

// lazy() remembers a failed import, so a retry needs a new component.
let EditEventModal = lazy(loadEditModal);
let CreateEventModal = lazy(loadCreateModal);

/** Starts the download early. The modal's boundary reports a failure. */
export function preloadEditEventModal(): void {
  loadEditModal().catch(() => {});
}

function ModalBoundary({
  onError,
  onClose,
  children,
}: {
  onError: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <ErrorBoundary
      fallback={null}
      onError={() => {
        onError();
        toast.error("Couldn't open the form. Try again.");
        onClose();
      }}
    >
      <Suspense fallback={null}>{children}</Suspense>
    </ErrorBoundary>
  );
}

export function LazyEditEventModal({
  event,
  onClose,
}: {
  event: EventType;
  onClose: () => void;
}): React.JSX.Element {
  return (
    <ModalBoundary
      onError={() => {
        EditEventModal = lazy(loadEditModal);
      }}
      onClose={onClose}
    >
      <EditEventModal
        event={event}
        open
        onOpenChange={(open) => {
          if (!open) onClose();
        }}
      />
    </ModalBoundary>
  );
}

export function LazyCreateEventModal({
  organizationId,
  onClose,
}: {
  organizationId: number;
  onClose: () => void;
}): React.JSX.Element {
  return (
    <ModalBoundary
      onError={() => {
        CreateEventModal = lazy(loadCreateModal);
      }}
      onClose={onClose}
    >
      <CreateEventModal
        organizationId={organizationId}
        open
        onOpenChange={(open) => {
          if (!open) onClose();
        }}
      />
    </ModalBoundary>
  );
}
