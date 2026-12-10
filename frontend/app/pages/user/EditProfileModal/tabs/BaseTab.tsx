import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';

import { profileFriendIdError, UpdateProfile } from '~/components/api/userAPI';
import {
  patchBaseProfile,
  type BasePatchPayload,
} from '~/components/api/userProfileApi';
import { friendIdNotFoundHint } from '~/components/events/EventSignupModal/FriendIdField';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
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
import { getLogger } from '~/lib/logger';
import { Sentry } from '~/lib/sentry';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserProfileStore } from '~/store/userProfileStore';
import type { UserProfileEntry } from '~/store/userProfileTypes';
import { useUserStore } from '~/store/userStore';

import { BaseProfileFormSchema, type BaseProfileFormValues } from '../schemas';

const log = getLogger('user.editProfile.base');

interface BaseTabProps {
  profile: UserProfileEntry;
  onSave?: () => void;
  onClose: () => void;
}

type FriendIdPatch = { steam_account_id: number; nickname?: string };

export default function BaseTab({ profile, onSave, onClose }: BaseTabProps) {
  const queryClient = useQueryClient();
  const currentUser = useUserStore((s) => s.currentUser);
  const isSelf = currentUser?.pk === profile.pk;
  const storedId = isSelf ? (currentUser.steam_account_id ?? null) : null;
  const verified = isSelf && !!currentUser.steam_account_verified;
  const flagged = isSelf && !verified && !!currentUser.steam_account_not_found;

  const form = useForm<BaseProfileFormValues>({
    resolver: zodResolver(BaseProfileFormSchema),
    defaultValues: {
      nickname: profile.base.nickname ?? '',
      steam_account_id: storedId != null ? String(storedId) : '',
    },
  });

  const finishSave = () => {
    queryClient.invalidateQueries({ queryKey: ['userProfile', profile.pk] });
    queryClient.invalidateQueries({ queryKey: ['user', profile.pk] });
    toast.success('Profile updated');
    onSave?.();
    onClose();
  };

  const reportFailure = (event: string, err: unknown) => {
    log.error(event, { userPk: profile.pk, error: String(err) });
    Sentry.captureException(err, {
      tags: { system: 'users', subsystem: 'profile' },
      extra: { userPk: profile.pk },
    });
    toast.error('Failed to update profile');
  };

  const friendIdMutation = useMutation({
    mutationFn: (patch: FriendIdPatch) => UpdateProfile(patch),
    onSuccess: (updated: UserType) => {
      const existing = useUserCacheStore.getState().getById(profile.pk);
      if (existing) {
        useUserCacheStore.getState().upsert({ ...existing, ...updated });
      }
      const currentProfile =
        useUserProfileStore.getState().entities[profile.pk];
      if (currentProfile && updated.nickname !== undefined) {
        useUserProfileStore.getState().upsert({
          ...currentProfile,
          base: { ...currentProfile.base, nickname: updated.nickname },
          _fetchedAt: Date.now(),
        });
      }
      if (useUserStore.getState().currentUser?.pk === profile.pk) {
        useUserStore.getState().patchCurrentUser(updated);
      }
      log.debug('friend_id_update_success', {
        userPk: profile.pk,
        notFound: updated.steam_account_not_found ?? null,
      });
      finishSave();
    },
    onError: (err) => {
      const message = profileFriendIdError(err);
      if (message) {
        log.info('friend_id_update_refused', { userPk: profile.pk });
        form.setError('steam_account_id', { type: 'server', message });
        return;
      }
      reportFailure('friend_id_update_failed', err);
    },
  });

  const mutation = useMutation({
    mutationFn: (patch: BasePatchPayload) => patchBaseProfile(patch),
    onSuccess: (updated) => {
      // userCacheStore: spread existing entry through the adapter's
      // upsert(), which preserves orgData/leagueData and runs its own
      // change-detection. Skip if the user isn't cached yet — the query
      // invalidation below covers that case.
      const existing = useUserCacheStore.getState().getById(profile.pk);
      if (existing) {
        useUserCacheStore.getState().upsert({ ...existing, ...updated });
      }

      // userProfileStore: same idea via its upsert() — built-in
      // hasChanged() short-circuits no-op writes.
      const currentProfile =
        useUserProfileStore.getState().entities[profile.pk];
      if (currentProfile) {
        useUserProfileStore.getState().upsert({
          ...currentProfile,
          base: { ...currentProfile.base, ...updated },
          _fetchedAt: Date.now(),
        });
      }

      // Navbar/header read nickname off currentUser, so patch it if the
      // edited row is the logged-in user.
      if (useUserStore.getState().currentUser?.pk === profile.pk) {
        useUserStore.getState().patchCurrentUser(updated);
      }

      // The profile-page header (UserProfilePage) reads the ['user', pk] query
      // (fetchUser), a DIFFERENT key — invalidate it too or the header keeps the
      // stale nickname until a manual refresh. The profile-edit acceptance
      // spec asserts the header updates without reload.
      log.debug('base_patch_success', { userPk: profile.pk, updated });
      finishSave();
    },
    onError: (err) => reportFailure('base_patch_failed', err),
  });

  const submitValues = (values: BaseProfileFormValues, recheck: boolean) => {
    const nicknameDirty = form.getFieldState('nickname').isDirty;
    const friendId = isSelf && !verified ? (values.steam_account_id ?? '') : '';
    const stored = storedId != null ? String(storedId) : '';
    if (isSelf && !verified && friendId === '' && stored !== '') {
      form.setError('steam_account_id', {
        type: 'validate',
        message: 'Enter your Friend ID',
      });
      return;
    }
    const sendFriendId =
      friendId !== '' && (friendId !== stored || (recheck && flagged));
    if (sendFriendId) {
      friendIdMutation.mutate({
        steam_account_id: Number(friendId),
        ...(nicknameDirty ? { nickname: values.nickname ?? '' } : {}),
      });
      return;
    }
    if (!nicknameDirty) {
      onClose();
      return;
    }
    mutation.mutate({ nickname: values.nickname ?? null });
  };

  const onSubmit = form.handleSubmit((values) => submitValues(values, false));
  const onRecheck = form.handleSubmit((values) => submitValues(values, true));

  const watchedNickname = form.watch('nickname');
  const watchedFriendId = (form.watch('steam_account_id') ?? '').trim();
  const showFlag =
    flagged && storedId != null && watchedFriendId === String(storedId);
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

        {isSelf && verified && storedId != null && (
          <div
            data-testid="edit-profile-friend-id-readonly"
            className="flex flex-col gap-1"
          >
            <span className="text-sm font-medium">Steam Friend ID</span>
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <Badge variant="secondary">{storedId}</Badge>
              <span className="text-xs text-muted-foreground">
                {`Verified by ${currentUser.steam_account_verified_org_name || 'site staff'}, contact them to change it`}
              </span>
            </p>
          </div>
        )}

        {isSelf && !verified && (
          <FormField
            control={form.control}
            name="steam_account_id"
            render={({ field, fieldState }) => (
              <FormItem>
                <FormLabel>Steam Friend ID</FormLabel>
                <div className="flex gap-2">
                  <FormControl>
                    <Input
                      placeholder="Your Friend ID (number from your Dotabuff URL)"
                      inputMode="numeric"
                      data-testid="edit-profile-friend-id"
                      {...field}
                      value={field.value ?? ''}
                    />
                  </FormControl>
                  {showFlag && (
                    <SecondaryButton
                      type="button"
                      className="shrink-0"
                      disabled={saving}
                      onClick={() => void onRecheck()}
                      data-testid="edit-profile-friend-id-recheck"
                    >
                      Check again
                    </SecondaryButton>
                  )}
                </div>
                {showFlag && !fieldState.error ? (
                  <p
                    data-testid="edit-profile-friend-id-not-found-hint"
                    className="text-sm text-warning"
                  >
                    {friendIdNotFoundHint(String(storedId))}
                  </p>
                ) : (
                  <FormDescription>
                    Organizers use it to invite you to lobbies. We check it with
                    Steam when you save.
                  </FormDescription>
                )}
                <FormMessage />
              </FormItem>
            )}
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
