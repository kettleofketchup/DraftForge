import { Link } from 'react-router';
import { profileEditUrl, verifiedFriendIdNote } from './friendId';

type Props = {
  verified?: boolean;
  verifiedBy?: string | null;
  /** The viewer's own pk; without it the note is plain ``fallback`` text. */
  profilePk?: number | null;
  linkTestId?: string;
  fallback?: string;
};

/** How a stored Friend ID can be changed: by its verifier, or from the profile. */
export function FriendIdChangeNote({
  verified,
  verifiedBy,
  profilePk,
  linkTestId,
  fallback = 'Change it from your profile',
}: Props) {
  if (verified) return <>{verifiedFriendIdNote(verifiedBy)}</>;
  if (profilePk == null) return <>{fallback}</>;
  return (
    <Link
      to={profileEditUrl(profilePk)}
      data-testid={linkTestId}
      className="underline underline-offset-2 hover:text-foreground"
    >
      Change it from your profile
    </Link>
  );
}
