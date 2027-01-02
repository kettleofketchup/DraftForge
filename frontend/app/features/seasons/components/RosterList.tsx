import { RosterStatusBadge } from '~/components/team/manage/RosterStatusBadge';
import { Badge } from '~/components/ui/badge';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import type { MemberOut, SeasonTeamOut } from '../schemas';
import { TONE_CLASS } from '../statusTone';
import { MmrCapSummary } from './MmrCapSummary';
import { SeasonStatusBadge } from './SeasonStatusBadge';

interface Props {
  members: MemberOut[] | null;
  captainPk?: number | null;
  testIdPrefix?: string;
  /** Adds the over-cap markers and the team MMR summary. */
  team?: SeasonTeamOut;
}

export const ROSTER_PRIVATE = 'Roster is private';
export const DELETED_USER = 'Deleted user';

/** A member's MMR, the over-player-cap marker, or staff's "No MMR" badge. */
export function MemberMmr({
  member,
  playerCap,
  testIdPrefix,
}: {
  member: MemberOut;
  playerCap: number | null;
  testIdPrefix: string;
}) {
  const pk = member.user?.pk ?? 'deleted';
  const mmr = member.league_mmr;
  if (mmr !== null && mmr > 0) {
    return (
      <span className="ml-auto flex shrink-0 items-center gap-2">
        {playerCap !== null && mmr > playerCap && (
          <Badge
            variant="outline"
            className={TONE_CLASS.error}
            data-testid={`roster-member-over-cap-${pk}`}
          >
            Above cap
          </Badge>
        )}
        <span
          className="text-xs tabular-nums text-muted-foreground"
          data-testid={`${testIdPrefix}-member-mmr-${pk}`}
        >
          {mmr} MMR
        </span>
      </span>
    );
  }
  if (member.is_league_member === null) return null;
  return (
    <Badge
      variant="outline"
      className={cn('ml-auto', TONE_CLASS.muted)}
      data-testid={`${testIdPrefix}-member-no-mmr-${pk}`}
    >
      No MMR
    </Badge>
  );
}

export function RosterList({
  members,
  captainPk,
  testIdPrefix = 'season-roster',
  team,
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
  const list = (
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
            <MemberMmr
              member={member}
              playerCap={team?.player_mmr_cap ?? null}
              testIdPrefix={testIdPrefix}
            />
          </li>
        );
      })}
    </ul>
  );
  return team ? (
    <div className="flex flex-col gap-3">
      {list}
      <MmrCapSummary team={team} testIdPrefix={testIdPrefix} />
    </div>
  ) : (
    list
  );
}
