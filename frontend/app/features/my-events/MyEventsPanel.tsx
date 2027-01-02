import { ChevronRight } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { Link } from 'react-router';
import { SecondaryButton } from '~/components/ui/buttons';
import { MyEventRow } from './MyEventRow';
import { useManagedEvents } from './queries';
import type { ManagedEvents } from './schemas';

function MyEventsList({ data }: { data: ManagedEvents }) {
  const { events, has_more: hasMore, list_organization: organization } = data;

  return (
    <>
      {events.length > 0 && (
        <ul className="divide-y divide-border/50 rounded-lg border border-border/50 bg-muted/25">
          {events.map((event) => (
            <MyEventRow key={event.id} event={event} />
          ))}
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
  const retryPressed = useRef(false);
  const { status } = view;

  useEffect(() => {
    if (status === 'error') return;
    const pressed = retryPressed.current;
    retryPressed.current = false;
    if (pressed && document.activeElement === document.body) {
      headingRef.current?.focus();
    }
  }, [status]);

  if (view.status === 'hidden') return null;

  return (
    <section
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
              className="aria-disabled:cursor-not-allowed aria-disabled:opacity-(--disabled-opacity)"
              onClick={() => {
                if (view.retrying) return;
                retryPressed.current = true;
                view.retry();
              }}
              data-testid="my-events-retry"
            >
              Retry
            </SecondaryButton>
          </div>
        ) : (
          <MyEventsList data={view.data} />
        )}
      </div>
    </section>
  );
}
