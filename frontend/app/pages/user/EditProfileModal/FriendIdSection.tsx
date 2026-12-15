import type { Control } from 'react-hook-form';
import { FriendIdField } from '~/components/events/EventSignupModal/FriendIdField';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { verifiedFriendIdNote } from '~/components/user/friendId';

import type { BaseProfileFormValues } from './schemas';

const DESCRIPTION =
  'The number on your Dotabuff profile URL, or your Steam Friend Code. We check it with Steam when you save.';

interface FriendIdSectionProps {
  control: Control<BaseProfileFormValues>;
  currentFriendId: number | null;
  verified: boolean;
  verifiedBy?: string | null;
  editing: boolean;
  /** Steam reported the stored ID as not found and the input still holds it. */
  showNotFound: boolean;
  recheckDisabled: boolean;
  onEdit: () => void;
  onCancelEdit: () => void;
  onRecheck: () => void;
}

export function FriendIdSection({
  control,
  currentFriendId,
  verified,
  verifiedBy,
  editing,
  showNotFound,
  recheckDisabled,
  onEdit,
  onCancelEdit,
  onRecheck,
}: FriendIdSectionProps) {
  const field = (
    <FriendIdField
      control={control as never}
      testId="edit-user-friend-id"
      description={showNotFound ? undefined : DESCRIPTION}
      notFoundId={
        showNotFound && currentFriendId != null
          ? String(currentFriendId)
          : undefined
      }
    />
  );

  if (currentFriendId == null) return field;

  if (verified || !editing) {
    return (
      <div
        data-testid="edit-user-friend-id-current"
        className="flex min-h-11 flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-base-200 px-3 py-2"
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted-foreground">Steam Friend ID</span>
          <Badge variant="secondary" data-testid="edit-user-friend-id-value">
            {currentFriendId}
          </Badge>
          {verified && (
            <Badge
              variant="outline"
              className="border-success/30 text-success"
              data-testid="edit-user-friend-id-verified"
            >
              Verified
            </Badge>
          )}
        </div>
        {verified ? (
          <span
            className="text-xs text-muted-foreground"
            data-testid="edit-user-friend-id-verified-note"
          >
            {verifiedFriendIdNote(verifiedBy)}
          </span>
        ) : (
          <SecondaryButton
            type="button"
            size="sm"
            onClick={onEdit}
            data-testid="edit-user-friend-id-change"
          >
            Change
          </SecondaryButton>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {field}
      <div className="flex flex-wrap gap-2">
        {showNotFound && (
          <SecondaryButton
            type="button"
            size="sm"
            disabled={recheckDisabled}
            onClick={onRecheck}
            data-testid="edit-user-friend-id-recheck"
          >
            Check again
          </SecondaryButton>
        )}
        <SecondaryButton
          type="button"
          size="sm"
          onClick={onCancelEdit}
          data-testid="edit-user-friend-id-keep"
        >
          Keep {currentFriendId}
        </SecondaryButton>
      </div>
    </div>
  );
}
