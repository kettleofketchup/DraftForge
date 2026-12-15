import {
  useMutation,
  useQueryClient,
  type UseMutationResult,
} from '@tanstack/react-query';
import { STEAM_VERIFICATION_DEPENDENT_KEYS } from '~/features/steam-verification/queryKeys';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserStore } from '~/store/userStore';
import { updateProfileFriendId } from './api';
import type { ProfileUpdateResponse } from './schemas';

function friendIdFields(data: ProfileUpdateResponse) {
  return {
    steam_account_id: data.steam_account_id,
    steam_account_verified: data.steam_account_verified,
    steam_account_verified_at: data.steam_account_verified_at,
    steam_account_exists_checked: data.steam_account_exists_checked,
    steam_account_not_found: data.steam_account_not_found,
  };
}

export function useUpdateProfileFriendId(): UseMutationResult<
  ProfileUpdateResponse,
  unknown,
  number
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (steamAccountId: number) =>
      updateProfileFriendId(steamAccountId),
    onSuccess: (data) => {
      const fields = friendIdFields(data);
      if (useUserStore.getState().currentUser?.pk === data.pk) {
        useUserStore.getState().patchCurrentUser(fields);
      }
      const cache = useUserCacheStore.getState();
      const existing = cache.getById(data.pk);
      if (existing) cache.upsert({ ...existing, ...fields });
      void queryClient.invalidateQueries({
        queryKey: ['userProfile', data.pk],
      });
      void queryClient.invalidateQueries({ queryKey: ['user', data.pk] });
      for (const queryKey of STEAM_VERIFICATION_DEPENDENT_KEYS) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });
}
