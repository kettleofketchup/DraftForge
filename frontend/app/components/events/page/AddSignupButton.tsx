import { UserPlus } from 'lucide-react';
import { useCallback, useMemo, useState } from 'react';
import type { AddMemberPayload } from '~/components/api/api';
import { isStaffReasonRequiredError } from '~/components/api/overridesAPI';
import type { EventSignupType } from '~/components/events/schemas';
import { staffReasonMode } from '~/components/events/staffReasonPolicy';
import { PrimaryButton } from '~/components/ui/buttons';
import { AddUserModal } from '~/components/user/AddUserModal';
import type { UserType } from '~/components/user/types';

import { useSignupActionsContext } from './SignupActionsProvider';

/** Staff Add User: places a site user on the event, asking for a reason when the policy needs one. */
export function AddSignupButton({
  signups,
  orgId,
  hasDiscordServer,
}: {
  /** Signups already on the event; their users show as added. */
  signups: EventSignupType[];
  orgId?: number;
  hasDiscordServer?: boolean;
}) {
  const { staffAction, placement, event, currentUserId } =
    useSignupActionsContext();
  const staffReasonPolicy = event.staff_reason_policy;
  const { collect } = staffAction;
  const { place } = placement;
  const [open, setOpen] = useState(false);

  const signupUserPks = useMemo(
    () => new Set(signups.map((s) => s.user)),
    [signups],
  );
  const entityContext = useMemo(() => ({ orgId }), [orgId]);

  const handleAddUser = useCallback(
    async (payload: AddMemberPayload): Promise<UserType> => {
      // The modal's Discord tab can hand back a discord_id with no user_id, and
      // adminAddSignup takes a site-user pk only; the throw surfaces as a toast.
      if (payload.user_id == null) {
        throw new Error(
          'Select a site user — adding a Discord member directly is not supported here yet.',
        );
      }
      const userId = payload.user_id;
      const collectReason = async (forceRequired = false) => {
        const reason = await collect('admin_add', {
          userId,
          forceRequired,
          title: 'Add user to event',
        });
        if (reason === null)
          throw new Error('Not added: a reason is required.');
        return reason;
      };
      let reason: string | undefined;
      if (
        staffReasonMode(staffReasonPolicy, 'admin_add', {
          isSelf: userId === currentUserId,
        }) === 'required'
      ) {
        reason = await collectReason();
      }
      const add = () => place(userId, reason);
      let resp;
      try {
        resp = await add();
      } catch (error) {
        if (!isStaffReasonRequiredError(error)) throw error;
        reason = await collectReason(true);
        resp = await add();
      }
      // AddUserModal reads `.pk` off this to track optimistic adds — the signup
      // itself has no pk, so hand back the user it embeds.
      const added = resp.user_data;
      return added
        ? {
            ...added,
            // The signup serializer nulls these; UserType models them as optional.
            positions: added.positions ?? undefined,
            avatarUrl: added.avatarUrl ?? undefined,
          }
        : { pk: payload.user_id, username: null };
    },
    [place, collect, staffReasonPolicy, currentUserId],
  );
  const checkIsAdded = useCallback(
    (user: UserType) => (user.pk != null ? signupUserPks.has(user.pk) : false),
    [signupUserPks],
  );

  return (
    <>
      <PrimaryButton
        size="sm"
        onClick={() => setOpen(true)}
        data-testid="admin-add-signup-btn"
      >
        <UserPlus className="h-4 w-4 mr-1" />
        Add User
      </PrimaryButton>
      {open && (
        <AddUserModal
          open={open}
          onOpenChange={setOpen}
          title="Add User to Event"
          entityContext={entityContext}
          onAdd={handleAddUser}
          isAdded={checkIsAdded}
          hasDiscordServer={!!hasDiscordServer}
        />
      )}
    </>
  );
}
