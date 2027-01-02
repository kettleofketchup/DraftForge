import type { EventSignupType } from '~/components/events/schemas';
import { ROSTER_BADGE_SIZE } from '~/components/team/manage/RosterStatusBadge';
import { Badge } from '~/components/ui/badge';
import {
  NOT_FOUND_TONE,
  UNVERIFIED_TONE,
} from '~/components/user/SteamVerificationBadge';
import { cn } from '~/lib/utils';

const FRIEND_ID_STATUS = {
  not_found: {
    label: 'Friend ID not found on Steam',
    title:
      'Steam has no account with this Friend ID. Ask the member to correct it before inviting.',
    tone: NOT_FOUND_TONE,
    testId: 'signup-friend-id-not-found',
  },
  unconfirmed: {
    label: 'Friend ID not confirmed',
    title:
      "Steam couldn't be reached the last time this Friend ID was checked. Check it before inviting.",
    tone: UNVERIFIED_TONE,
    testId: 'signup-friend-id-unconfirmed',
  },
} as const;

export function signupFriendIdLabel(
  signup: Pick<EventSignupType, 'friend_id_status'>,
): string | null {
  return signup.friend_id_status
    ? FRIEND_ID_STATUS[signup.friend_id_status].label
    : null;
}

export function SignupFriendIdBadge({
  signup,
}: {
  signup: Pick<EventSignupType, 'id' | 'friend_id_status'>;
}) {
  if (!signup.friend_id_status) return null;
  const { label, title, tone, testId } =
    FRIEND_ID_STATUS[signup.friend_id_status];
  return (
    <Badge
      variant="outline"
      className={cn(ROSTER_BADGE_SIZE, tone)}
      title={title}
      data-testid={`${testId}-${signup.id}`}
    >
      {label}
    </Badge>
  );
}
