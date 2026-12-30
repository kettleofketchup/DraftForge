import { RosterStatusBadge } from '~/components/team/manage/RosterStatusBadge';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import type { MemberOut } from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';

interface Props {
  members: MemberOut[] | null;
  captainPk?: number | null;
  testIdPrefix?: string;
}

export const ROSTER_PRIVATE = 'Roster is private';
export const DELETED_USER = 'Deleted user';

export function RosterList({
  members,
  captainPk,
  testIdPrefix = 'season-roster',
}: Props) {
  if (members === null) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid={`${testIdPrefix}-private`}
      >
        {ROSTER_PRIVATE}
      </p>
    );
  }
  if (members.length === 0) {
    return <p className="text-sm text-muted-foreground">No members.</p>;
  }
  return (
    <ul className="flex flex-col gap-2" data-testid={`${testIdPrefix}-list`}>
      {members.map((member, index) => {
        const user = member.user;
        const isCaptain = !!user && user.pk === captainPk;
        return (
          <li
            key={user?.pk ?? `deleted-${index}`}
            className="flex min-w-0 items-center gap-2"
            data-testid={`${testIdPrefix}-member-${user?.pk ?? 'deleted'}`}
          >
            <UserAvatar
              user={user ?? undefined}
              size="sm"
              border={isCaptain ? 'captain' : 'none'}
              fallbackName={user ? undefined : DELETED_USER}
            />
            <span className="min-w-0 truncate">
              {user ? DisplayName(user) : DELETED_USER}
            </span>
            {isCaptain && <RosterStatusBadge status="captain" />}
            {member.role === 'substitute' && (
              <SeasonStatusBadge kind="role" status="substitute" />
            )}
            {member.league_mmr !== null && (
              <span className="ml-auto text-xs tabular-nums text-muted-foreground">
                {member.league_mmr} MMR
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
