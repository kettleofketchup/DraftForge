import { useQueryClient } from '@tanstack/react-query';
import { CircleAlert, Clock, UserCheck } from 'lucide-react';
import { useRef } from 'react';
import { Link } from 'react-router';
import { toast } from 'sonner';
import { eventNextAction } from '~/components/events/eventNextAction';
import { EventStateBadge } from '~/components/events/EventStateBadge';
import { EventState } from '~/components/events/schemas';
import {
  brandAriaDisabled,
  EditButton,
  PrimaryButton,
} from '~/components/ui/buttons';
import type { DialogOpenerProps } from '~/hooks/useDialogOpener';
import { invalidateEventLists, useEventActionMutation } from '~/hooks/useEvent';
import { extractApiError } from '~/lib/apiError';
import type { PendingConfirm } from './PendingConfirmation';
import { applyEventToManagedList } from './queries';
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

interface RowActions {
  viewerPk: number;
  confirmOpener: DialogOpenerProps;
  onConfirm: (pending: PendingConfirm) => void;
}

function NextStep({
  event,
  describedBy,
  viewerPk,
  confirmOpener,
  onConfirm,
}: RowActions & { event: ManagedEvent; describedBy?: string }) {
  const queryClient = useQueryClient();
  const { openSignups } = useEventActionMutation(event.id);
  const inFlight = useRef(false);
  const action = eventNextAction(event);
  if (!action) return null;

  const shared = {
    className: `flex-1 sm:flex-none ${brandAriaDisabled}`,
    'aria-label': `${action.label} for ${event.name}`,
    'data-next-step': '',
    'data-testid': `my-events-next-${event.id}`,
  };

  if ('to' in action) {
    return (
      <PrimaryButton asChild {...shared}>
        <Link to={action.to}>{action.label}</Link>
      </PrimaryButton>
    );
  }

  const { kind, label } = action;

  const open = async () => {
    inFlight.current = true;
    try {
      const opened = await openSignups.mutateAsync();
      toast.success('Signups opened');
      applyEventToManagedList(queryClient, viewerPk, opened);
    } catch (err: unknown) {
      toast.error(extractApiError(err) ?? 'Failed to open signups');
      void invalidateEventLists(queryClient);
    } finally {
      inFlight.current = false;
    }
  };

  return (
    <PrimaryButton
      {...shared}
      {...(kind === 'open-signups'
        ? { 'aria-describedby': describedBy }
        : confirmOpener)}
      aria-disabled={openSignups.isPending}
      onClick={() => {
        if (inFlight.current) return;
        if (kind === 'open-signups') void open();
        else onConfirm({ kind, event });
      }}
    >
      {label}
    </PrimaryButton>
  );
}

export function MyEventRow({
  event,
  editOpener,
  editLoading,
  onEdit,
  ...actions
}: RowActions & {
  event: ManagedEvent;
  editOpener: DialogOpenerProps;
  editLoading: boolean;
  onEdit: () => void;
}) {
  const opensAt = upcomingOpening(event);
  const openingId = `my-events-opening-${event.id}`;

  return (
    <li
      className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
      data-row-id={event.id}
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
            <span id={openingId} className="inline-flex items-center gap-1">
              <Clock className="size-4 shrink-0" aria-hidden="true" />
              Signups open automatically {formatWhen(opensAt)}
            </span>
          )}
        </div>
      </div>
      <div className="flex gap-2 empty:hidden sm:shrink-0">
        {event.user_can_edit && (
          <EditButton
            {...editOpener}
            className={brandAriaDisabled}
            aria-label={`Edit ${event.name}`}
            aria-disabled={editLoading}
            onClick={onEdit}
            data-testid={`my-events-edit-${event.id}`}
          >
            Edit
          </EditButton>
        )}
        <NextStep
          event={event}
          describedBy={opensAt ? openingId : undefined}
          {...actions}
        />
      </div>
    </li>
  );
}
