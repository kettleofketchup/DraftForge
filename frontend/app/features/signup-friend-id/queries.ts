import type { QueryClient } from '@tanstack/react-query';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { EventSignupType } from '~/components/events/schemas';
import { replaceSignup } from '~/components/events/signupOptimistic';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import { STEAM_VERIFICATION_DEPENDENT_KEYS } from '~/features/steam-verification/queryKeys';
import { useUserStore } from '~/store/userStore';
import { setMyFriendId, setSignupFriendId } from './api';

function invalidateEventSignups(
  queryClient: QueryClient,
  eventId: number,
  orgId: number | undefined,
): void {
  void queryClient.invalidateQueries({ queryKey: ['event-signups', eventId] });
  void queryClient.invalidateQueries({ queryKey: ['event', eventId] });
  void queryClient.invalidateQueries({
    queryKey: ['event-signup-history', eventId],
  });
  if (orgId) {
    void queryClient.invalidateQueries({ queryKey: orgUsersQueryKey(orgId) });
  }
  for (const queryKey of STEAM_VERIFICATION_DEPENDENT_KEYS) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export interface SignupFriendIdVars {
  signupId: number;
  steamAccountId: string;
}

export function useSetSignupFriendId(eventId: number, orgId?: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ signupId, steamAccountId }: SignupFriendIdVars) =>
      setSignupFriendId(signupId, steamAccountId),
    onSuccess: (updated: EventSignupType) => {
      queryClient.setQueryData<EventSignupType[]>(
        ['event-signups', eventId],
        (old) => (old ? replaceSignup(old, updated) : old),
      );
      invalidateEventSignups(queryClient, eventId, orgId);
    },
  });
}

export function useSetMyFriendId(eventId: number, orgId: number | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (steamAccountId: string) => {
      if (!orgId) throw new Error('The event has no organization.');
      return setMyFriendId(orgId, steamAccountId);
    },
    onSuccess: (data) => {
      const store = useUserStore.getState();
      const pk = store.currentUser?.pk;
      store.patchCurrentUser({
        steam_account_id: data.steam_account_id,
        steam_account_verified: data.steam_account_verified,
        steam_account_verified_at: data.steam_account_verified_at,
        steam_account_exists_checked: data.steam_account_exists_checked,
      });
      if (pk != null) {
        void queryClient.invalidateQueries({
          queryKey: ['user-dota-profile', pk],
        });
        void queryClient.invalidateQueries({ queryKey: ['userProfile', pk] });
        void queryClient.invalidateQueries({ queryKey: ['user', pk] });
      }
      invalidateEventSignups(queryClient, eventId, orgId);
    },
  });
}
