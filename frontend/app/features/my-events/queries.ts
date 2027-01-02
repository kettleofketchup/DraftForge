import { useQuery, type QueryClient } from '@tanstack/react-query';
import { isAxiosError } from 'axios';
import { useState } from 'react';
import type { EventType } from '~/components/events/schemas';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { getManagedEvents } from './api';
import { ManagedEventSchema, type ManagedEvents } from './schemas';

export const managedEventsKey = (viewerPk: number) =>
  ['events', 'managed', viewerPk] as const;

export type ManagedEventsView =
  | { status: 'hidden' }
  | { status: 'error'; retrying: boolean; retry: () => void }
  | { status: 'ready'; viewerPk: number; data: ManagedEvents };

const HIDDEN: ManagedEventsView = { status: 'hidden' };

function isAuthRefusal(error: unknown): boolean {
  const status = isAxiosError(error) ? error.response?.status : undefined;
  return status === 401 || status === 403;
}

function hasRoleIds(user: UserType | undefined): boolean {
  return [
    user?.admin_organization_ids,
    user?.staff_organization_ids,
    user?.admin_league_ids,
    user?.staff_league_ids,
  ].some((ids) => !!ids?.length);
}

export function useManagedEvents(): ManagedEventsView {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const hasRole = useUserStore((s) => hasRoleIds(s.currentUser));
  const resolved = useUserStore((s) => s.currentUserStatus === 'resolved');

  const { data, error, isFetching, refetch } = useQuery({
    queryKey: managedEventsKey(viewerPk ?? 0),
    queryFn: getManagedEvents,
    enabled: resolved && viewerPk != null && hasRole,
    retry: (count, err) => !isAuthRefusal(err) && count < 1,
  });

  // Refetching a query without data clears its error, so remember whose first load failed.
  const [failedPk, setFailedPk] = useState<number | null>(null);
  const refused = isAuthRefusal(error);
  let failed = failedPk;
  if (data || refused) failed = null;
  else if (error) failed = viewerPk;
  if (failed !== failedPk) setFailedPk(failed);

  if (viewerPk == null || !hasRole || refused) return HIDDEN;
  if (data) {
    return data.viewer_pk === viewerPk && data.has_role
      ? { status: 'ready', viewerPk, data }
      : HIDDEN;
  }
  if (failed !== viewerPk) return HIDDEN;
  return {
    status: 'error',
    retrying: isFetching,
    retry: () => void refetch(),
  };
}

/** Applies a mutation's response to the cached list, ahead of the refetch. */
export function applyEventToManagedList(
  queryClient: QueryClient,
  viewerPk: number,
  event: EventType,
): void {
  queryClient.setQueryData<ManagedEvents>(
    managedEventsKey(viewerPk),
    (current) => {
      if (!current?.events.some((row) => row.id === event.id)) return undefined;
      const state = ManagedEventSchema.shape.state.safeParse(event.state);
      return {
        ...current,
        events: current.events.flatMap((row) => {
          if (row.id !== event.id) return [row];
          if (!state.success) return [];
          return [
            {
              ...row,
              name: event.name,
              state: state.data,
              scheduled_at: event.scheduled_at,
              ends_at: event.ends_at,
              signups_open_at: event.signups_open_at,
              tournament: event.tournament,
              signup_count: event.signup_count,
              confirmed_count: event.confirmed_count,
            },
          ];
        }),
      };
    },
  );
}
