import { TriangleAlert } from 'lucide-react';
import type { Control } from 'react-hook-form';
import { FriendIdField } from '~/components/events/EventSignupModal/FriendIdField';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';

import type { BaseProfileFormValues } from './schemas';

const DESCRIPTION =
  'The number on your Dotabuff profile URL, or your Steam Friend Code.';

interface FriendIdSectionProps {
  control: Control<BaseProfileFormValues>;
  currentFriendId: number | null;
  verified: boolean;
  editing: boolean;
  onEdit: () => void;
  onCancelEdit: () => void;
}

export function FriendIdSection({
  control,
  currentFriendId,
  verified,
  editing,
  onEdit,
  onCancelEdit,
}: FriendIdSectionProps) {
  const field = (
    <FriendIdField
      control={control as never}
      testId="edit-user-friend-id"
      description={DESCRIPTION}
    />
  );

  if (currentFriendId == null) return field;

  if (!editing) {
    return (
      <div
        data-testid="edit-user-friend-id-current"
        className="flex min-h-11 flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-base-200 px-3 py-2"
      >
        <div className="flex items-center gap-2">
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
        <SecondaryButton
          type="button"
          size="sm"
          onClick={onEdit}
          data-testid="edit-user-friend-id-change"
        >
          Change
        </SecondaryButton>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      {field}
      {verified && (
        <div
          role="alert"
          data-testid="edit-user-friend-id-verified-warning"
          className="flex items-start gap-2 rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-sm text-warning"
        >
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          <span>
            Your Friend ID {currentFriendId} is verified. Changing it removes
            the verification, and an organizer will need to confirm the new ID.
          </span>
        </div>
      )}
      <div>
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
