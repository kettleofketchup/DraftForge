import { CircleAlert, Clock, UserCheck } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { EventStateBadge } from '~/components/events/EventStateBadge';
import { EventState } from '~/components/events/schemas';
import type { ManagedEvent } from './schemas';

function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function upcomingOpening(event: ManagedEvent): string | null {
  const { state, signups_open_at: opensAt } = event;
  if (state !== EventState.UPCOMING || !opensAt) return null;
  return new Date(opensAt) > new Date() ? opensAt : null;
}

const CUE = 'inline-flex items-center gap-1 font-medium text-warning';

export function MyEventRow({
  event,
  children,
}: {
  event: ManagedEvent;
  children?: ReactNode;
}) {
  const opensAt = upcomingOpening(event);

  return (
    <li
      className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
      data-testid={`my-events-row-${event.id}`}
    >
      <div className="min-w-0 space-y-1 text-sm text-muted-foreground sm:flex-1">
        <div className="flex flex-col items-start gap-1 sm:flex-row sm:items-center sm:gap-3">
          <Link
            to={`/events/${event.id}`}
            className="min-w-0 max-w-full rounded-sm text-base font-semibold break-words text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {event.name}
          </Link>
          <EventStateBadge state={event.state} />
        </div>
        <div className="flex flex-col sm:flex-row sm:gap-2">
          <span className="min-w-0 break-words">{event.organization_name}</span>
          <span className="hidden sm:inline" aria-hidden="true">
            ·
          </span>
          <time dateTime={event.scheduled_at} className="sm:shrink-0">
            {formatWhen(event.scheduled_at)}
          </time>
        </div>
        <div className="flex flex-col gap-1 sm:flex-row sm:flex-wrap sm:gap-x-4">
          <span>
            {event.signup_count} signup{event.signup_count !== 1 ? 's' : ''} /{' '}
            {event.confirmed_count} confirmed
          </span>
          {event.is_overdue && (
            <span className={CUE}>
              <CircleAlert className="size-4" aria-hidden="true" />
              {event.state === EventState.IN_PROGRESS
                ? 'Past end time'
                : 'Past start time'}
            </span>
          )}
          {event.pending_count > 0 && (
            <span className={CUE}>
              <UserCheck className="size-4" aria-hidden="true" />
              {event.pending_count} to approve
            </span>
          )}
          {opensAt && (
            <span
              id={`my-events-opening-${event.id}`}
              className="inline-flex items-center gap-1"
            >
              <Clock className="size-4 shrink-0" aria-hidden="true" />
              Signups open automatically {formatWhen(opensAt)}
            </span>
          )}
        </div>
      </div>
      {children && <div className="flex gap-2 sm:shrink-0">{children}</div>}
    </li>
  );
}
