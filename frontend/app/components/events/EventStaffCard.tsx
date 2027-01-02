import { useQueryClient } from '@tanstack/react-query';
import { Crown, UserPlus, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';

import type {
  AddMemberPayload,
  EventRepeaterType,
  EventStaffPayload,
} from '~/components/api/api';
import type { EventStaffUser, EventType } from '~/components/events/schemas';
import { PrimaryButton, SecondaryButton } from '~/components/ui/buttons';
import { Card, CardContent, CardHeader } from '~/components/ui/card';
import { AddUserModal, findSearchedUser } from '~/components/user/AddUserModal';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { usePointValues } from '~/features/contributions';
import type { OrgFeatureAccess } from '~/features/org-features';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import {
  useEventActionMutation,
  useRepeaterStaffMutation,
} from '~/hooks/useEvent';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';

const log = getLogger('EventStaffCard');

export interface StaffPointValues {
  event_host: number;
  event_helper: number;
}

export interface EventStaffCardProps {
  event: EventType;
  canEdit: boolean;
  showPoints: boolean;
  pointValues?: StaffPointValues;
  hasDiscordServer?: boolean;
}

type StaffState = Pick<EventType, 'host' | 'helpers'>;
type StaffScope = 'event' | 'series';

interface StaffCardProps extends Omit<EventStaffCardProps, 'event'> {
  scope: StaffScope;
  source: Pick<EventType, 'id' | 'organization' | 'host' | 'helpers'>;
  mutation: {
    mutateAsync: (payload: EventStaffPayload) => Promise<unknown>;
    isPending: boolean;
  };
}

type PickerMode = 'host' | 'helper';

function staffKey(state: StaffState): string {
  return JSON.stringify([
    state.host?.pk ?? null,
    state.helpers.map((h) => h.pk).sort((a, b) => a - b),
  ]);
}

function logSaveFailure(scope: StaffScope, id: number, err: unknown): void {
  const status = (err as { response?: { status?: number } })?.response?.status;
  const context = {
    ...(scope === 'event' ? { eventId: id } : { repeaterId: id }),
    status,
    error: extractApiError(err),
  };
  if (status != null && status >= 400 && status < 500) {
    log.warn('event_staff_save_failed', context);
  } else {
    log.error('event_staff_save_failed', context);
  }
}

function StaffRow({
  user,
  role,
  points,
  onRemove,
  removeTestId,
}: {
  user: EventStaffUser;
  role: string;
  points: number | null;
  onRemove?: () => void;
  removeTestId?: string;
}) {
  return (
    <div className="flex items-center gap-2 py-1.5">
      <UserAvatar user={user} size="sm" />
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-sm font-semibold text-foreground">
          {DisplayName(user)}
        </span>
        <span className="text-xs text-muted-foreground">{role}</span>
      </div>
      {points !== null && (
        <span className="text-xs font-medium text-primary">+{points} pts</span>
      )}
      {onRemove && (
        <SecondaryButton
          type="button"
          size="sm"
          color="red"
          onClick={onRemove}
          aria-label={`Remove ${DisplayName(user)}`}
          data-testid={removeTestId}
        >
          <X className="h-4 w-4" />
        </SecondaryButton>
      )}
    </div>
  );
}

export function EventStaffCard({ event, ...props }: EventStaffCardProps) {
  const { setEventStaff } = useEventActionMutation(event.id);
  return (
    <StaffCard
      {...props}
      scope="event"
      source={event}
      mutation={setEventStaff}
    />
  );
}

export function SeriesStaffCard({
  repeater,
  isOrgAdmin,
  hasDiscordServer,
}: {
  repeater: EventRepeaterType;
  isOrgAdmin: boolean;
  hasDiscordServer: boolean;
}) {
  const mutation = useRepeaterStaffMutation(repeater.id);
  const canEdit = isOrgAdmin && repeater.user_can_manage_event_staff;
  if (!canEdit && !repeater.host && !repeater.helpers.length) return null;
  return (
    <StaffCard
      key={`${repeater.id}-${canEdit}`}
      scope="series"
      source={repeater}
      mutation={mutation}
      canEdit={canEdit}
      hasDiscordServer={hasDiscordServer}
      showPoints={false}
    />
  );
}

function StaffCard({
  scope,
  source,
  mutation,
  canEdit,
  showPoints,
  pointValues,
  hasDiscordServer = false,
}: StaffCardProps) {
  const queryClient = useQueryClient();
  const label = scope === 'event' ? 'Event' : 'Series';
  const server = useMemo<StaffState>(
    () => ({ host: source.host, helpers: source.helpers }),
    [source.host, source.helpers],
  );
  const serverKey = staffKey(server);
  const [pending, setPending] = useState<StaffState>(server);
  const [baseKey, setBaseKey] = useState(serverKey);
  const [picker, setPicker] = useState<PickerMode | null>(null);
  const [pickerSession, setPickerSession] = useState(0);
  const pickerOpener = useDialogOpener(picker !== null);
  const [draftConflict, setDraftConflict] = useState(false);

  if (baseKey !== serverKey) {
    const pendingKey = staffKey(pending);
    setBaseKey(serverKey);
    if (pendingKey === baseKey || pendingKey === serverKey) {
      setPending(server);
      setDraftConflict(false);
    } else {
      setDraftConflict(true);
    }
  }

  const openPicker = (mode: PickerMode): void => {
    setPickerSession((n) => n + 1);
    setPicker(mode);
  };

  const dirty = staffKey(pending) !== serverKey;
  const hostPoints = showPoints && pointValues ? pointValues.event_host : null;
  const helperPoints =
    showPoints && pointValues ? pointValues.event_helper : null;

  const resolveUser = (pk: number): EventStaffUser => {
    const known = [
      pending.host,
      ...pending.helpers,
      server.host,
      ...server.helpers,
    ].find((u) => u?.pk === pk);
    return (
      known ??
      findSearchedUser(queryClient, pk) ?? {
        pk,
        username: `User #${pk}`,
        nickname: null,
        avatarUrl: null,
      }
    );
  };

  const handlePick = async (payload: AddMemberPayload): Promise<UserType> => {
    if (payload.user_id == null) {
      throw new Error(
        'Select a site user; Discord members without an account cannot be assigned.',
      );
    }
    const user = resolveUser(payload.user_id);
    if (picker === 'host') {
      setPending((s) => ({
        host: user,
        helpers: s.helpers.filter((h) => h.pk !== user.pk),
      }));
      setPicker(null);
    } else {
      setPending((s) => ({
        host: s.host?.pk === user.pk ? null : s.host,
        helpers: s.helpers.some((h) => h.pk === user.pk)
          ? s.helpers
          : [...s.helpers, user],
      }));
    }
    return {
      pk: user.pk,
      username: user.username,
      nickname: user.nickname,
    } as UserType;
  };

  const isPicked = (user: UserType): boolean => {
    if (user.pk == null) return false;
    if (picker === 'host') return pending.host?.pk === user.pk;
    return pending.helpers.some((h) => h.pk === user.pk);
  };

  const discard = (): void => {
    setPending(server);
    setDraftConflict(false);
  };

  const save = async (): Promise<void> => {
    const payload = {
      host_id: pending.host?.pk ?? null,
      helper_ids: pending.helpers.map((h) => h.pk),
    };
    try {
      await mutation.mutateAsync(payload);
      setDraftConflict(false);
      toast.success(`${label} staff saved`);
    } catch (err: unknown) {
      logSaveFailure(scope, source.id, err);
      toast.error(extractApiError(err) || `Failed to save ${scope} staff`);
    }
  };

  const empty = !pending.host && pending.helpers.length === 0;

  return (
    <Card
      data-testid={`${scope}-staff-card`}
      className={scope === 'series' ? 'mb-6' : undefined}
    >
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Host &amp; Helpers</h3>
        {canEdit && (
          <div className="flex flex-wrap items-center gap-2">
            <SecondaryButton
              type="button"
              size="sm"
              {...pickerOpener(picker === 'host')}
              onClick={() => openPicker('host')}
              data-testid="event-host-edit-btn"
            >
              <Crown className="h-4 w-4 mr-1.5" />
              {pending.host ? 'Change host' : 'Set host'}
            </SecondaryButton>
            <SecondaryButton
              type="button"
              size="sm"
              {...pickerOpener(picker === 'helper')}
              onClick={() => openPicker('helper')}
              data-testid="event-helper-add-btn"
            >
              <UserPlus className="h-4 w-4 mr-1.5" />
              Add helper
            </SecondaryButton>
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-1">
        {scope === 'series' && (
          <p className="text-sm text-muted-foreground pb-2">
            The host and helpers can manage each new scheduled or one-off event
            in this series and its tournament. Existing events and organization
            roles stay unchanged.
          </p>
        )}
        {scope === 'event' && canEdit && (
          <p className="text-sm text-muted-foreground pb-2">
            The host and helpers are admins of this event’s tournament.
          </p>
        )}
        {empty && (
          <p className="text-sm text-muted-foreground">
            No host or helpers assigned.
          </p>
        )}
        {pending.host && (
          <StaffRow
            user={pending.host}
            role="Host"
            points={hostPoints}
            onRemove={
              canEdit
                ? () => setPending((s) => ({ ...s, host: null }))
                : undefined
            }
            removeTestId="event-host-remove-btn"
          />
        )}
        {pending.helpers.map((helper) => (
          <StaffRow
            key={helper.pk}
            user={helper}
            role="Helper"
            points={helperPoints}
            onRemove={
              canEdit
                ? () =>
                    setPending((s) => ({
                      ...s,
                      helpers: s.helpers.filter((h) => h.pk !== helper.pk),
                    }))
                : undefined
            }
            removeTestId={`event-helper-remove-${helper.pk}`}
          />
        ))}
        {canEdit && dirty && draftConflict && (
          <p
            className="text-xs text-muted-foreground"
            data-testid="event-staff-conflict-note"
          >
            Host or helpers were changed elsewhere. Saving replaces those
            changes; Discard loads them.
          </p>
        )}
        {canEdit && dirty && (
          <div className="flex justify-end gap-2 pt-2">
            <SecondaryButton
              type="button"
              size="sm"
              onClick={discard}
              disabled={mutation.isPending}
              data-testid="event-staff-reset-btn"
            >
              Discard
            </SecondaryButton>
            <PrimaryButton
              type="button"
              size="sm"
              onClick={() => void save()}
              disabled={mutation.isPending}
              data-testid="event-staff-save-btn"
            >
              Save
            </PrimaryButton>
          </div>
        )}
      </CardContent>
      {canEdit && (
        <AddUserModal
          key={pickerSession}
          open={picker !== null}
          onOpenChange={(open) => {
            if (!open) setPicker(null);
          }}
          title={
            picker === 'host' ? `Choose ${label} Host` : `Add ${label} Helper`
          }
          entityContext={{ orgId: source.organization }}
          onAdd={handlePick}
          isAdded={isPicked}
          hasDiscordServer={hasDiscordServer}
        />
      )}
    </Card>
  );
}

export interface EventStaffSectionProps {
  event: EventType;
  access: OrgFeatureAccess;
  hasDiscordServer: boolean;
}

export function EventStaffSection({
  event,
  access,
  hasDiscordServer,
}: EventStaffSectionProps) {
  const canEdit = event.user_can_manage_event_staff && access.settled;
  const showPoints = access.settled && access.canManageContributions;
  const { data: rows } = usePointValues(event.organization, access);
  const pointValues = useMemo<StaffPointValues | undefined>(() => {
    if (!rows) return undefined;
    const byKind = new Map(rows.map((r) => [r.kind, r.points]));
    const host = byKind.get('event_host');
    const helper = byKind.get('event_helper');
    return host !== undefined && helper !== undefined
      ? { event_host: host, event_helper: helper }
      : undefined;
  }, [rows]);

  if (!canEdit && !event.host && event.helpers.length === 0) return null;

  return (
    <EventStaffCard
      event={event}
      canEdit={canEdit}
      showPoints={showPoints}
      pointValues={pointValues}
      hasDiscordServer={hasDiscordServer}
    />
  );
}
