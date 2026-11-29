import type { QueryClient } from '@tanstack/react-query';
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { useCallback, useEffect, useMemo } from 'react';

import type {
  CancelEventOptions,
  DeleteEventOptions,
  EventRepeaterListItem,
  EventRepeaterType,
  EventStaffPayload,
  EventWritePayload,
  SignupBody,
  SpotTransferResponse,
} from '~/components/api/api';
import {
  adminAddSignup as adminAddSignupAPI,
  approveSignup as approveSignupAPI,
  cancelEvent as cancelEventAPI,
  cancelSignup as cancelSignupAPI,
  completeEvent as completeEventAPI,
  confirmSignup as confirmSignupAPI,
  createEvent as createEventAPI,
  createEventRepeater as createEventRepeaterAPI,
  deleteEvent as deleteEventAPI,
  deleteEventRepeater as deleteEventRepeaterAPI,
  demoteSignup as demoteSignupAPI,
  getEvent,
  getEventRepeater,
  getEventRepeaters,
  getEvents,
  getEventSignupHistory,
  getEventSignups,
  openSignups as openSignupsAPI,
  reinstateSignup as reinstateSignupAPI,
  rejectSignup as rejectSignupAPI,
  reopenSignups as reopenSignupsAPI,
  restartTournament as restartTournamentAPI,
  setEventStaff as setEventStaffAPI,
  signupForEvent,
  startRollCall as startRollCallAPI,
  startTournament as startTournamentAPI,
  subscribeToRepeater,
  transferSpot as transferSpotAPI,
  unconfirmSignup as unconfirmSignupAPI,
  unsubscribeFromRepeater,
  updateEvent as updateEventAPI,
  updateEventRepeater as updateEventRepeaterAPI,
  updateOrgEventDefaults,
  voidWithdrawal as voidWithdrawalAPI,
} from '~/components/api/api';
import type {
  EventListItem,
  EventSignupType,
  EventType,
} from '~/components/events/schemas';
import type {
  PendingSignupAction,
  SignupAction,
} from '~/components/events/signupOptimistic';
import {
  isSignupAction,
  overlayPendingSignups,
  replaceSignup,
  signupIdOf,
  upsertSignup,
} from '~/components/events/signupOptimistic';
import type { GameTypeValue } from '~/components/game/constants';
import { organizationQueryKey } from '~/components/organization/hooks/useOrganization';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import { PositionSchema } from '~/components/user/schemas';
import type { PositionsType, UserType } from '~/components/user/types';
import { invalidatePermissionChecks } from '~/features/discord-permissions/lifecycle';
import type { PermissionScope } from '~/features/discord-permissions/schemas';
import {
  invalidateConductQueries,
  invalidateOrgContributionQueries,
  invalidateOrgStandingQueries,
  invalidatePromotionQueries,
} from '~/features/org-features/queryKeys';
import { nextCursor } from '~/hooks/useTournamentList';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserStore } from '~/store/userStore';

/** Lists filter and sort on state and signup counts, so refresh them all. */
export async function invalidateEventLists(
  queryClient: QueryClient,
): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: ['events'] });
}

export function useEvents(
  params?: {
    organization?: number;
    state?: string;
    states?: string[];
    search?: string;
    ordering?: string;
    event_repeater?: number;
  },
  options?: { enabled?: boolean },
) {
  return useQuery<EventListItem[]>({
    queryKey: ['events', params],
    queryFn: () => getEvents(params),
    enabled: options?.enabled,
  });
}

/** Drops manage flags computed for a different viewer (e.g. cached across a logout). */
export function forViewer(
  event: EventType,
  viewerPk: number | null,
): EventType {
  if ((event.manage_viewer_pk ?? null) === viewerPk) return event;
  if (!event.user_can_manage && !event.user_can_manage_event_staff)
    return event;
  return {
    ...event,
    user_can_manage: false,
    user_can_manage_event_staff: false,
  };
}

export function useEvent(eventId: number | null) {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const select = useCallback(
    (event: EventType) => forViewer(event, viewerPk),
    [viewerPk],
  );
  return useQuery<EventType, Error, EventType>({
    queryKey: ['event', eventId],
    queryFn: () => getEvent(eventId!),
    enabled: eventId !== null,
    select,
  });
}

export function useEventSignups(eventId: number | null) {
  return useQuery<EventSignupType[]>({
    queryKey: ['event-signups', eventId],
    queryFn: () => getEventSignups(eventId!),
    enabled: eventId !== null,
    staleTime: 5 * 1000, // 5s — signups change frequently during event lifecycle
  });
}

export type SignupHistoryFilters = { user?: number; action?: string };

export const signupHistoryKey = (
  eventId: number,
  filters: SignupHistoryFilters,
) => ['event-signup-history', eventId, filters] as const;

export function useSignupHistory(
  eventId: number | undefined,
  filters: SignupHistoryFilters,
  enabled: boolean,
) {
  const key: SignupHistoryFilters = {
    ...(filters.user !== undefined && { user: filters.user }),
    ...(filters.action !== undefined && { action: filters.action }),
  };
  return useInfiniteQuery({
    queryKey: signupHistoryKey(eventId ?? 0, key),
    queryFn: ({ pageParam }) =>
      getEventSignupHistory(eventId!, {
        ...key,
        ...(pageParam !== null && { cursor: pageParam }),
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => nextCursor(last.next),
    enabled: !!eventId && enabled,
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  });
}

export function invalidateSignupHistory(
  queryClient: QueryClient,
  eventId: number,
): void {
  void queryClient.invalidateQueries({
    queryKey: ['event-signup-history', eventId],
  });
}

export function removeSignupHistoryQueries(
  queryClient: QueryClient,
  eventId: number,
): void {
  queryClient.removeQueries({ queryKey: ['event-signup-history', eventId] });
}

const SignupPositionsSchema = PositionSchema.omit({ pk: true }).partial();

/** Mirror what a signup writes to the user (Friend ID, positions) into the stores. */
export function syncCurrentUserFromSignup(body: SignupBody): void {
  const { currentUser, patchCurrentUser } = useUserStore.getState();
  if (!currentUser?.pk) return;
  const submitted = String(body.profile?.steam_account_id ?? '').trim();
  if (submitted && currentUser.steam_account_id == null) {
    patchCurrentUser({ steam_account_id: Number(submitted) });
  }
  const raw = body.profile?.positions;
  const parsed = raw == null ? null : SignupPositionsSchema.safeParse(raw);
  if (!parsed?.success) return;
  const positions = {
    ...currentUser.positions,
    ...parsed.data,
  } as PositionsType;
  patchCurrentUser({ positions });
  const cache = useUserCacheStore.getState();
  const base = cache.getById(currentUser.pk) ?? currentUser;
  cache.upsert({ ...base, positions } as UserType);
}

export function useSignupMutation(eventId: number) {
  const queryClient = useQueryClient();
  // Use a Zustand selector so the hook reactively tracks user changes.
  const currentUserPk = useUserStore((s) => s.currentUser?.pk ?? null);

  return useMutation({
    mutationFn: (body: SignupBody) => signupForEvent(eventId, body),
    onSuccess: (_signup, body) => {
      syncCurrentUserFromSignup(body);
      queryClient.invalidateQueries({ queryKey: ['event', eventId] });
      queryClient.invalidateQueries({ queryKey: ['event-signups', eventId] });
      void invalidateEventLists(queryClient);
      queryClient.invalidateQueries({
        queryKey: ['event-lobby-password', eventId],
      });
      invalidateSignupHistory(queryClient, eventId);
      if (currentUserPk != null) {
        // Match useUserDotaProfile's queryKey shape: ['user-dota-profile', userPk, orgId].
        // We don't have orgId in scope here, so invalidate the prefix — TanStack
        // Query treats this as "match any orgId for this user."
        queryClient.invalidateQueries({
          queryKey: ['user-dota-profile', currentUserPk],
        });
        if (body.profile?.positions != null) {
          // Edit Profile seeds its form once from cached data; drop it so the next open refetches.
          queryClient.removeQueries({
            queryKey: ['userProfile', currentUserPk],
          });
          queryClient.invalidateQueries({ queryKey: ['user', currentUserPk] });
        }
      }
      const orgId = queryClient.getQueryData<EventType>([
        'event',
        eventId,
      ])?.organization;
      if (orgId) {
        void queryClient.invalidateQueries({
          queryKey: orgUsersQueryKey(orgId),
        });
      }
      void invalidateConductQueries(queryClient, orgId);
    },
  });
}

export function useEventActionMutation(eventId: number) {
  const queryClient = useQueryClient();
  return {
    openSignups: useMutation({
      mutationFn: () => openSignupsAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, eventId);
      },
    }),
    startRollCall: useMutation({
      mutationFn: () => startRollCallAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateConductQueries(queryClient, data.organization);
      },
    }),
    reopenSignups: useMutation({
      // Corrective transition; no optimistic update intentionally.
      mutationFn: () => reopenSignupsAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateConductQueries(queryClient, data.organization);
      },
    }),
    startTournament: useMutation({
      mutationFn: () => startTournamentAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateConductQueries(queryClient, data.organization);
      },
    }),
    cancelEvent: useMutation({
      // A changed key detaches pending mutations instead of replacing their options.
      mutationKey: ['event', eventId, 'cancel'],
      onMutate: () => ({ eventId }) as const,
      mutationFn: (options: CancelEventOptions | void) =>
        cancelEventAPI(eventId, options || undefined),
      onSuccess: (data, _options, { eventId: affectedEventId }) => {
        queryClient.setQueryData(['event', affectedEventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, affectedEventId);
        void invalidateConductQueries(queryClient, data.organization);
        void invalidateOrgStandingQueries(queryClient, data.organization);
        void queryClient.invalidateQueries({
          queryKey: ['event-signups', affectedEventId],
        });
      },
    }),
    deleteEvent: useMutation({
      mutationKey: ['event', eventId, 'delete'],
      retry: false,
      onMutate: () =>
        ({
          eventId,
          orgId: queryClient.getQueryData<EventType>(['event', eventId])
            ?.organization,
        }) as const,
      mutationFn: (options: DeleteEventOptions | void) =>
        deleteEventAPI(eventId, options || undefined),
      onSuccess: (_data, _options, { eventId: affectedEventId, orgId }) => {
        void invalidateEventLists(queryClient);
        queryClient.removeQueries({ queryKey: ['event', affectedEventId] });
        queryClient.removeQueries({
          queryKey: ['event-signups', affectedEventId],
        });
        removeSignupHistoryQueries(queryClient, affectedEventId);
        void invalidateConductQueries(queryClient);
        void invalidateOrgStandingQueries(queryClient, orgId);
        if (orgId != null) void invalidatePromotionQueries(queryClient, orgId);
      },
    }),
    restartTournament: useMutation({
      mutationFn: () => restartTournamentAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateConductQueries(queryClient, data.organization);
        void invalidateOrgStandingQueries(queryClient, data.organization);
      },
    }),
    completeEvent: useMutation({
      mutationFn: () => completeEventAPI(eventId),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        void invalidateEventLists(queryClient);
        void invalidateOrgStandingQueries(queryClient, data.organization);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateConductQueries(queryClient, data.organization);
      },
    }),
    setEventStaff: useMutation({
      mutationFn: (payload: EventStaffPayload) =>
        setEventStaffAPI(eventId, payload),
      onSuccess: (data) => {
        queryClient.setQueryData(['event', eventId], data);
        invalidateSignupHistory(queryClient, eventId);
        void invalidateOrgContributionQueries(queryClient, data.organization);
        void queryClient.invalidateQueries({
          queryKey: organizationQueryKey(data.organization),
        });
      },
    }),
  };
}

export const repeaterKeys = {
  lists: () => ['event-repeaters'] as const,
  list: (params?: { organization?: number }) =>
    ['event-repeaters', params] as const,
  detail: (id: number | null) => ['repeater', id] as const,
  subscribers: (id: number) => ['repeater-subscribers', id] as const,
};

export function useEventRepeaters(
  params?: { organization?: number },
  options?: { enabled?: boolean },
) {
  return useQuery<EventRepeaterListItem[]>({
    queryKey: repeaterKeys.list(params),
    queryFn: () => getEventRepeaters(params),
    enabled: options?.enabled,
  });
}

export function useEventRepeater(id: number | null) {
  return useQuery<EventRepeaterType>({
    queryKey: repeaterKeys.detail(id),
    queryFn: () => getEventRepeater(id as number),
    enabled: id !== null,
  });
}

export function useCreateEventMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      payload,
      openSignups = false,
    }: {
      payload: EventWritePayload;
      openSignups?: boolean;
    }) => createEventAPI(payload, openSignups),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['events'] });
      queryClient.invalidateQueries({ queryKey: repeaterKeys.lists() });
    },
  });
}

export function useCreateEventRepeaterMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: Partial<EventRepeaterType>) =>
      createEventRepeaterAPI(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['events'] });
      queryClient.invalidateQueries({ queryKey: repeaterKeys.lists() });
    },
  });
}

export function useUpdateEventRepeaterMutation(repeaterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: Partial<EventRepeaterType>) =>
      updateEventRepeaterAPI(repeaterId, payload),
    onSuccess: async () => {
      await invalidatePermissionChecks(queryClient, {}, 'reset');
      queryClient.invalidateQueries({ queryKey: repeaterKeys.lists() });
      queryClient.invalidateQueries({
        queryKey: repeaterKeys.detail(repeaterId),
      });
      queryClient.invalidateQueries({ queryKey: ['events'] });
      // The series cascade may have changed its events' passwords.
      queryClient.invalidateQueries({
        queryKey: ['repeater-lobby-password', repeaterId],
      });
      queryClient.invalidateQueries({ queryKey: ['event-lobby-password'] });
    },
  });
}

export function useDeleteEventRepeaterMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (repeater: { id: number; organization: number }) =>
      deleteEventRepeaterAPI(repeater.id),
    onSuccess: (_data, repeater) => {
      queryClient.removeQueries({ queryKey: repeaterKeys.detail(repeater.id) });
      queryClient.invalidateQueries({ queryKey: ['events'] });
      queryClient.invalidateQueries({ queryKey: repeaterKeys.lists() });
      void queryClient.invalidateQueries({ queryKey: ['event'] });
      void queryClient.invalidateQueries({ queryKey: ['event-signups'] });
      void queryClient.invalidateQueries({
        queryKey: ['event-signup-history'],
      });
      void invalidateConductQueries(queryClient, repeater.organization);
      void invalidateOrgStandingQueries(queryClient, repeater.organization);
      void invalidatePromotionQueries(queryClient, repeater.organization);
    },
  });
}

export function useUpdateEventMutation(eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: EventWritePayload) =>
      updateEventAPI(eventId, payload),
    onSuccess: async (data) => {
      await invalidatePermissionChecks(
        queryClient,
        {
          predicate: (query) => {
            const scope = query.queryKey[2] as PermissionScope | undefined;
            return scope?.kind === 'event' && scope.eventId === eventId;
          },
        },
        'reset',
      );
      queryClient.setQueryData(['event', eventId], data);
      queryClient.invalidateQueries({ queryKey: ['events'] });
      // The Activity Log + Task Schedule panels poll on their own
      // cadences; invalidate them here so reminder-timing edits surface
      // immediately instead of after the next 15s poll.
      queryClient.invalidateQueries({ queryKey: ['event-discord', eventId] });
      queryClient.invalidateQueries({
        queryKey: ['event-task-schedule', eventId],
      });
      queryClient.invalidateQueries({
        queryKey: ['event-lobby-password', eventId],
      });
      void invalidateConductQueries(queryClient, data.organization);
      void invalidateOrgStandingQueries(queryClient, data.organization);
      void invalidatePromotionQueries(queryClient, data.organization);
    },
  });
}

/** Mutation key shared by the staff signup actions, including admin add. */
export const signupActionKey = (eventId: number) =>
  ['signup-action', eventId] as const;

export interface SignupActionVars {
  id: number;
  reason?: string;
}

export interface VoidWithdrawalVars extends SignupActionVars {
  acknowledged_codes?: string[];
}

export interface TransferSpotVars extends SignupActionVars {
  recipient_user_id: number;
  acknowledged_codes?: string[];
}

export interface AdminAddVars {
  userId: number;
  reason?: string;
}

/**
 * Staff actions on individual signups. Rows update straight away: pending
 * actions are drawn over the list by `useOptimisticEventSignups`, each
 * success writes the server's row into the cache, and the list, event and
 * lobby password refetch once the last in-flight action settles. A failed
 * action simply stops being drawn, which rolls the row back.
 */
export function useSignupActionMutations(eventId: number) {
  const queryClient = useQueryClient();
  const signupsKey = ['event-signups', eventId];
  const eventOrg = () =>
    queryClient.getQueryData<EventType>(['event', eventId])?.organization;

  const invalidateAfterSignupActions = () => {
    // This mutation still counts itself, so 1 means it is the last one.
    if (queryClient.isMutating({ mutationKey: signupActionKey(eventId) }) > 1)
      return;
    queryClient.invalidateQueries({ queryKey: signupsKey });
    queryClient.invalidateQueries({ queryKey: ['event', eventId] });
    void invalidateEventLists(queryClient);
    invalidateSignupHistory(queryClient, eventId);
    queryClient.invalidateQueries({
      queryKey: ['event-lobby-password', eventId],
    });
    void invalidateConductQueries(queryClient, eventOrg());
  };

  const options = <TVars>(
    action: SignupAction,
    mutationFn: (vars: TVars) => Promise<EventSignupType>,
  ) => ({
    mutationKey: [...signupActionKey(eventId), action],
    mutationFn,
    onMutate: () => queryClient.cancelQueries({ queryKey: signupsKey }),
    onSuccess: (updated: EventSignupType) => {
      queryClient.setQueryData<EventSignupType[]>(signupsKey, (old) =>
        old ? replaceSignup(old, updated) : old,
      );
    },
    onSettled: invalidateAfterSignupActions,
  });

  return {
    approve: useMutation(
      options(
        'approve',
        ({ id, mmr, reason }: { id: number; mmr?: number; reason?: string }) =>
          approveSignupAPI(id, { mmr, reason }),
      ),
    ),
    reject: useMutation(
      options('reject', ({ id, reason }: SignupActionVars) =>
        rejectSignupAPI(id, reason),
      ),
    ),
    confirm: useMutation(
      options('confirm', ({ id, reason }: SignupActionVars) =>
        confirmSignupAPI(id, reason),
      ),
    ),
    cancel: useMutation(
      options('cancel', ({ id, reason }: SignupActionVars) =>
        cancelSignupAPI(id, reason),
      ),
    ),
    unconfirm: useMutation(
      options('unconfirm', ({ id, reason }: SignupActionVars) =>
        unconfirmSignupAPI(id, reason),
      ),
    ),
    demote: useMutation(
      options('demote', ({ id, reason }: SignupActionVars) =>
        demoteSignupAPI(id, reason),
      ),
    ),
    reinstate: useMutation(
      options('reinstate', ({ id, reason }: SignupActionVars) =>
        reinstateSignupAPI(id, reason),
      ),
    ),
    voidWithdrawal: useMutation(
      options(
        'void_withdrawal',
        ({ id, reason, acknowledged_codes }: VoidWithdrawalVars) =>
          voidWithdrawalAPI(id, { reason, acknowledged_codes }),
      ),
    ),
    transfer: useMutation({
      mutationKey: [...signupActionKey(eventId), 'transfer'],
      mutationFn: ({ id, ...body }: TransferSpotVars) =>
        transferSpotAPI(id, body),
      onMutate: () => queryClient.cancelQueries({ queryKey: signupsKey }),
      onSuccess: ({ giver, recipient }: SpotTransferResponse) => {
        queryClient.setQueryData<EventSignupType[]>(signupsKey, (old) =>
          old ? upsertSignup(upsertSignup(old, giver), recipient) : old,
        );
      },
      onSettled: invalidateAfterSignupActions,
    }),
    adminAdd: useMutation({
      mutationKey: [...signupActionKey(eventId), 'admin_add'],
      mutationFn: ({ userId, reason }: AdminAddVars) =>
        adminAddSignupAPI(eventId, userId, reason),
      onSettled: () => {
        // The backend makes the added user an OrgUser.
        const orgId = eventOrg();
        if (orgId)
          void queryClient.invalidateQueries({
            queryKey: orgUsersQueryKey(orgId),
          });
        invalidateAfterSignupActions();
      },
    }),
  };
}

/** In-flight signup actions for an event, oldest first. */
export function usePendingSignupActions(
  eventId: number | null,
): PendingSignupAction[] {
  const entries = useMutationState({
    filters: {
      mutationKey: signupActionKey(eventId ?? 0),
      status: 'pending',
    },
    select: (mutation) => ({
      action: mutation.options.mutationKey?.[2],
      id: signupIdOf(mutation.state.variables),
      submittedAt: mutation.state.submittedAt,
    }),
  });
  return useMemo(
    () =>
      entries
        .filter(
          (e): e is { action: SignupAction; id: number; submittedAt: number } =>
            isSignupAction(e.action) && e.id !== null,
        )
        .sort((a, b) => a.submittedAt - b.submittedAt)
        .map(({ action, id }) => ({ action, id })),
    [entries],
  );
}

/**
 * Signups with in-flight staff actions already applied, plus the ids of
 * rows that still have a request outstanding.
 */
export function useOptimisticEventSignups(
  eventId: number | null,
  eventState: string | undefined,
) {
  const query = useEventSignups(eventId);
  const pending = usePendingSignupActions(eventId);
  const server = query.data;
  const signups = useMemo(
    () => overlayPendingSignups(server ?? EMPTY_SIGNUPS, pending, eventState),
    [server, pending, eventState],
  );
  const pendingIds = useMemo(
    () => new Set(pending.map((p) => p.id)),
    [pending],
  );
  return { ...query, signups, pendingIds };
}

const EMPTY_SIGNUPS: EventSignupType[] = [];

export function useRepeaterSubscriptionMutation() {
  const queryClient = useQueryClient();
  const onSuccess = (_data: void, repeaterId: number) => {
    queryClient.invalidateQueries({ queryKey: repeaterKeys.lists() });
    queryClient.invalidateQueries({
      queryKey: repeaterKeys.detail(repeaterId),
    });
    queryClient.invalidateQueries({
      queryKey: repeaterKeys.subscribers(repeaterId),
    });
  };
  return {
    subscribe: useMutation({
      mutationFn: (repeaterId: number) => subscribeToRepeater(repeaterId),
      onSuccess,
    }),
    unsubscribe: useMutation({
      mutationFn: (repeaterId: number) => unsubscribeFromRepeater(repeaterId),
      onSuccess,
    }),
  };
}

export function useUpdateOrgDefaultsMutation(orgId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Record<string, unknown> }) =>
      updateOrgEventDefaults(id, data),
    onSuccess: async () => {
      await invalidatePermissionChecks(
        queryClient,
        {
          predicate: (query) => {
            const scope = query.queryKey[2] as PermissionScope | undefined;
            return scope?.kind === 'org' && scope.orgId === orgId;
          },
        },
        'reset',
      );
      queryClient.invalidateQueries({
        queryKey: ['org-event-defaults', orgId],
      });
    },
  });
}

/** After fetching signups, upsert all signup users into the entity adapter cache. */
export function useEventSignupUsers(
  signups: EventSignupType[] | undefined,
  /**
   * Optional event organization id. When provided, each user's org-scoped
   * cache slot is hydrated with the signup's org MMR + `org_user_pk` so
   * `<UserStrip organizationId={...} />` can show the right MMR badge
   * without a second fetch.
   */
  eventOrgId: number | null | undefined,
  /** The event's game: `org_user_mmr` is filed under it. */
  gameType: GameTypeValue,
) {
  useEffect(() => {
    if (!signups) return;
    const users: (UserType & { pk: number })[] = [];
    for (const s of signups) {
      if (!s.user_data) continue;
      const base = { ...s.user_data } as UserType & { pk: number };
      if (eventOrgId && s.org_user_pk != null && s.org_user_mmr != null) {
        base.orgUserPk = s.org_user_pk;
        base.mmr = s.org_user_mmr;
        base.mmr_game_type = gameType;
        if (s.org_user_game_mmrs) base.game_mmrs = s.org_user_game_mmrs;
      }
      users.push(base);
    }
    if (users.length > 0) {
      useUserCacheStore
        .getState()
        .upsert(users, eventOrgId ? { orgId: eventOrgId } : undefined);
    }
  }, [signups, eventOrgId, gameType]);
}
