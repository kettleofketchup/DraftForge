import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import type {
  EventRepeaterListItem,
  EventRepeaterType,
  EventStaffPayload,
} from '~/components/api/api';
import {
  createEventRepeater as createEventRepeaterAPI,
  deleteEventRepeater as deleteEventRepeaterAPI,
  getEventRepeater,
  getEventRepeaters,
  setRepeaterStaff,
  subscribeToRepeater,
  unsubscribeFromRepeater,
  updateEventRepeater as updateEventRepeaterAPI,
} from '~/components/api/api';
import { invalidatePermissionChecks } from '~/features/discord-permissions/lifecycle';
import {
  invalidateConductQueries,
  invalidateOrgStandingQueries,
  invalidatePromotionQueries,
} from '~/features/org-features/queryKeys';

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

export function useRepeaterStaffMutation(repeaterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: EventStaffPayload) =>
      setRepeaterStaff(repeaterId, payload),
    onSuccess: (data) => {
      queryClient.setQueryData(repeaterKeys.detail(repeaterId), data);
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
