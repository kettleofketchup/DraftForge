import { ChevronRight } from 'lucide-react';
import { useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import { brandAriaDisabled, SecondaryButton } from '~/components/ui/buttons';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import { MyEventRow } from './MyEventRow';
import {
  PendingConfirmation,
  type PendingConfirm,
} from './PendingConfirmation';
import { useManagedEvents } from './queries';
import type { ManagedEvent, ManagedEvents } from './schemas';
import { useRowFocusFallback } from './useRowFocusFallback';

function MyEventsList({
  data,
  renderRow,
}: {
  data: ManagedEvents;
  renderRow: (event: ManagedEvent) => ReactNode;
}) {
  const { events, has_more: hasMore, list_organization: organization } = data;

  return (
    <>
      {events.length > 0 && (
        <ul className="divide-y divide-border/50 rounded-lg border border-border/50 bg-muted/25">
          {events.map(renderRow)}
        </ul>
      )}
      {events.length === 0 && !hasMore && (
        <p className="text-muted-foreground" data-testid="my-events-empty">
          {data.create_organizations.length > 0
            ? 'No active events. Create one to get started.'
            : 'No active events in your leagues.'}
        </p>
      )}
      {hasMore && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm text-muted-foreground">
          {events.length > 1 && (
            <p>Showing the {events.length} events that need you first.</p>
          )}
          <Link
            to={
              organization == null
                ? '/events'
                : `/organizations/${organization}?tab=events`
            }
            className="inline-flex min-h-11 items-center gap-1 rounded-sm text-primary [text-decoration-line:var(--link-cue)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-0"
            data-testid="my-events-see-all"
          >
            See all events
            <ChevronRight className="size-4" aria-hidden="true" />
          </Link>
        </div>
      )}
    </>
  );
}

export function MyEventsPanel(): React.JSX.Element | null {
  const view = useManagedEvents();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const [confirm, setConfirm] = useState<PendingConfirm | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const confirmOpener = useDialogOpener(confirmOpen);
  useRowFocusFallback(
    sectionRef,
    headingRef,
    view.status === 'ready' ? view.data.events : undefined,
    confirmOpen,
  );

  if (view.status === 'hidden') return null;

  return (
    <section
      ref={sectionRef}
      aria-labelledby="my-events-heading"
      className="px-4 py-6"
      data-testid="my-events-panel"
    >
      <div className="mx-auto max-w-6xl">
        <h2
          ref={headingRef}
          id="my-events-heading"
          tabIndex={-1}
          className="mb-3 w-fit rounded-sm text-xl font-bold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          data-testid="my-events-heading"
        >
          My events
        </h2>
        {view.status === 'error' ? (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-muted-foreground">
              Couldn&apos;t load your events.
            </p>
            <SecondaryButton
              aria-disabled={view.retrying}
              className={brandAriaDisabled}
              onClick={() => {
                if (!view.retrying) view.retry();
              }}
              data-testid="my-events-retry"
            >
              Retry
            </SecondaryButton>
          </div>
        ) : (
          <MyEventsList
            data={view.data}
            renderRow={(event) => (
              <MyEventRow
                key={event.id}
                event={event}
                viewerPk={view.viewerPk}
                confirmOpener={confirmOpener(
                  confirmOpen && confirm?.event.id === event.id,
                )}
                onConfirm={(next) => {
                  setConfirm(next);
                  setConfirmOpen(true);
                }}
              />
            )}
          />
        )}
      </div>
      {view.status === 'ready' && confirm && (
        <PendingConfirmation
          key={`${confirm.kind}-${confirm.event.id}`}
          pending={confirm}
          open={confirmOpen}
          onOpenChange={setConfirmOpen}
          viewerPk={view.viewerPk}
        />
      )}
    </section>
  );
}
