import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';

import {
  patchBaseProfile,
  type BasePatchPayload,
} from '~/components/api/userProfileApi';
import { CancelButton } from '~/components/ui/buttons/CancelButton';
import { SubmitButton } from '~/components/ui/buttons/SubmitButton';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import {
  profileFriendIdError,
  useUpdateProfileFriendId,
} from '~/features/profile-friend-id';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { Sentry } from '~/lib/sentry';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserProfileStore } from '~/store/userProfileStore';
import type { UserProfileEntry } from '~/store/userProfileTypes';
import { useUserStore } from '~/store/userStore';

import { FriendIdSection } from '../FriendIdSection';
import { BaseProfileFormSchema, type BaseProfileFormValues } from '../schemas';

const log = getLogger('user.editProfile.base');

interface BaseTabProps {
  profile: UserProfileEntry;
  onSave?: () => void;
  onClose: () => void;
}

export default function BaseTab({ profile, onSave, onClose }: BaseTabProps) {
  const queryClient = useQueryClient();
  const currentUser = useUserStore((s) => s.currentUser);
  const isSelf = currentUser?.pk === profile.pk;
  const currentFriendId = isSelf
    ? (currentUser.steam_account_id ?? null)
    : null;
  const verified = isSelf && !!currentUser.steam_account_verified;
  const flagged =
    isSelf &&
    !verified &&
    currentFriendId != null &&
    !!currentUser.steam_account_not_found;
  const storedInput = currentFriendId != null ? String(currentFriendId) : '';
  const [editingFriendId, setEditingFriendId] = useState(flagged);
  const friendIdMutation = useUpdateProfileFriendId();

  const form = useForm<BaseProfileFormValues>({
    resolver: zodResolver(BaseProfileFormSchema),
    defaultValues: {
      nickname: profile.base.nickname ?? '',
      steam_account_id: flagged ? storedInput : '',
    },
  });

  const friendIdInputShown =
    isSelf && !verified && (currentFriendId == null || editingFriendId);

  useEffect(() => {
    if (friendIdInputShown) form.setFocus('steam_account_id');
  }, [friendIdInputShown, form]);

  const applyUpdatedUser = (updated: Partial<UserType>) => {
    const existing = useUserCacheStore.getState().getById(profile.pk);
    if (existing) {
      useUserCacheStore.getState().upsert({ ...existing, ...updated });
    }
    const currentProfile = useUserProfileStore.getState().entities[profile.pk];
    if (currentProfile) {
      const { nickname, avatar } = updated;
      useUserProfileStore.getState().upsert({
        ...currentProfile,
        base: {
          ...currentProfile.base,
          ...(nickname !== undefined && { nickname }),
          ...(avatar !== undefined && { avatar }),
        },
        _fetchedAt: Date.now(),
      });
    }
    if (useUserStore.getState().currentUser?.pk === profile.pk) {
      useUserStore.getState().patchCurrentUser(updated);
    }
  };

  const mutation = useMutation({
    mutationFn: (patch: BasePatchPayload) => patchBaseProfile(patch),
    onSuccess: (updated) => {
      applyUpdatedUser(updated);
      // UserProfilePage's header reads the ['user', pk] query, not
      // ['userProfile', pk]; both must refresh without a reload.
      queryClient.invalidateQueries({ queryKey: ['userProfile', profile.pk] });
      queryClient.invalidateQueries({ queryKey: ['user', profile.pk] });
      log.debug('base_patch_success', { userPk: profile.pk, updated });
    },
    onError: (err) => {
      log.error('base_patch_failed', {
        userPk: profile.pk,
        error: String(err),
      });
      Sentry.captureException(err, {
        tags: { system: 'users', subsystem: 'profile' },
        extra: { userPk: profile.pk },
      });
      toast.error('Failed to update profile');
    },
  });

  const submitValues = async (
    values: BaseProfileFormValues,
    recheck: boolean,
  ) => {
    const payload: BasePatchPayload = {};
    if (form.getFieldState('nickname').isDirty) {
      payload.nickname = values.nickname ?? null;
    }
    const friendIdInput = values.steam_account_id ?? '';
    const newFriendId =
      friendIdInputShown && friendIdInput !== '' ? Number(friendIdInput) : null;
    const friendIdChanged =
      newFriendId !== null &&
      (newFriendId !== currentFriendId || (recheck && flagged));
    const nicknameChanged = Object.keys(payload).length > 0;
    if (!friendIdChanged && !nicknameChanged) {
      onClose();
      return;
    }
    if (friendIdChanged) {
      try {
        const updated = await friendIdMutation.mutateAsync(newFriendId);
        log.debug('friend_id_update_success', {
          userPk: profile.pk,
          notFound: updated.steam_account_not_found,
        });
      } catch (err) {
        const fieldMessage = profileFriendIdError(err);
        if (fieldMessage) {
          log.info('friend_id_update_refused', { userPk: profile.pk });
          form.setError('steam_account_id', {
            type: 'server',
            message: fieldMessage,
          });
          return;
        }
        log.error('friend_id_update_failed', {
          userPk: profile.pk,
          error: String(err),
        });
        toast.error(extractApiError(err) ?? 'Failed to update Friend ID');
        return;
      }
      setEditingFriendId(false);
      form.resetField('steam_account_id', { defaultValue: '' });
    }
    if (nicknameChanged) {
      try {
        await mutation.mutateAsync(payload);
      } catch {
        return;
      }
    }
    toast.success('Profile updated');
    onSave?.();
    onClose();
  };

  const onSubmit = form.handleSubmit((values) => submitValues(values, false));
  const onRecheck = form.handleSubmit((values) => submitValues(values, true));

  const watchedNickname = form.watch('nickname');
  const watchedFriendId = (form.watch('steam_account_id') ?? '').trim();
  const saving = mutation.isPending || friendIdMutation.isPending;

  return (
    <Form {...form}>
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        {/* Avatar is Discord-synced (avatar-hash, not URL) and not user-editable.
            Showing the current avatar here as a read-only display so the user
            can confirm their identity in the modal. */}
        <div className="flex items-center gap-4">
          <UserAvatar
            user={{
              pk: profile.pk,
              nickname: watchedNickname ?? null,
              avatar: profile.base.avatar ?? null,
            }}
            size="lg"
          />
          <p className="text-sm text-base-content/70">
            Avatar is synced from Discord automatically.
          </p>
        </div>

        <FormField
          control={form.control}
          name="nickname"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Nickname</FormLabel>
              <FormControl>
                <Input
                  placeholder="Enter your nickname"
                  data-testid="edit-user-nickname"
                  {...field}
                  value={field.value ?? ''}
                />
              </FormControl>
              <FormDescription>
                Display name shown on your profile
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />

        {isSelf && (
          <FriendIdSection
            control={form.control}
            currentFriendId={currentFriendId}
            verified={verified}
            verifiedBy={currentUser.steam_account_verified_org_name}
            editing={editingFriendId}
            showNotFound={flagged && watchedFriendId === storedInput}
            recheckDisabled={saving}
            onEdit={() => setEditingFriendId(true)}
            onCancelEdit={() => {
              setEditingFriendId(false);
              form.resetField('steam_account_id', { defaultValue: '' });
            }}
            onRecheck={() => void onRecheck()}
          />
        )}

        <div className="flex justify-end gap-2 pt-4">
          <CancelButton type="button" onClick={onClose}>
            Cancel
          </CancelButton>
          <SubmitButton
            loading={saving}
            loadingText="Saving..."
            data-testid="edit-user-save"
          >
            Save Changes
          </SubmitButton>
        </div>
      </form>
    </Form>
  );
}
