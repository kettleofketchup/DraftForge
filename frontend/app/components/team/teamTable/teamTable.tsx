import { memo, useMemo } from 'react';
import { PlayerPopover } from '~/components/player';
import type { TeamType } from '~/components/tournament/types';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '~/components/ui/table';
import { DisplayName } from '~/components/user/avatar';
import { RolePositions } from '~/components/user/positions';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { UserStrip } from '~/components/user/UserStrip';
import {
  formatRating,
  personLabel,
  type PinnedDisplayTeam,
  type PinnedPerson,
} from '~/features/team-states/view';
import { cn } from '~/lib/utils';

interface TeamTableProps {
  team?: TeamType;
  /** Compact mode: shorter usernames, smaller positions */
  compact?: boolean;
  /** Use UserStrip layout instead of table rows */
  useStrips?: boolean;
  /** Optional organization ID for scoped MMR display */
  organizationId?: number;
  /** Recorded team state; takes precedence over `team` and renders frozen ratings. */
  pinned?: PinnedDisplayTeam;
}

const sameLiveTeam = (prev: TeamType, next: TeamType): boolean => {
  if (prev.pk !== next.pk) return false;
  if (prev.name !== next.name) return false;
  if (prev.captain?.pk !== next.captain?.pk) return false;
  if (prev.deputy_captain?.pk !== next.deputy_captain?.pk) return false;
  const prevMembers = prev.members || [];
  const nextMembers = next.members || [];
  if (prevMembers.length !== nextMembers.length) return false;
  for (let i = 0; i < prevMembers.length; i++) {
    const a = prevMembers[i];
    const b = nextMembers[i];
    if (a !== b && (a?.pk !== b?.pk || a?.mmr !== b?.mmr)) return false;
  }
  return true;
};

export const teamTablePropsAreEqual = (
  prevProps: TeamTableProps,
  nextProps: TeamTableProps,
): boolean => {
  if (prevProps.compact !== nextProps.compact) return false;
  if (prevProps.useStrips !== nextProps.useStrips) return false;
  if (prevProps.organizationId !== nextProps.organizationId) return false;

  const prevPinned = prevProps.pinned;
  const nextPinned = nextProps.pinned;
  if (prevPinned || nextPinned) {
    return (
      prevPinned?.stateId === nextPinned?.stateId &&
      prevPinned?.source === nextPinned?.source
    );
  }

  if (prevProps.team === nextProps.team) return true;
  if (!prevProps.team || !nextProps.team) return false;
  return sameLiveTeam(prevProps.team, nextProps.team);
};

export const TeamTable: React.FC<TeamTableProps> = memo(
  ({ team, compact = false, useStrips = false, organizationId, pinned }) => {
    // Memoize sorted members to avoid mutation and recalculation
    const members = useMemo(() => {
      if (!team?.members || team.members.length === 0) return [];

      // Use spread to avoid mutating original array
      return [...team.members].sort((a: UserType, b: UserType) => {
        if (!a.mmr && !b.mmr) return 0;
        if (!a.mmr) return 1; // Treat undefined MMR as lower
        if (!b.mmr) return -1; // Treat undefined MMR as lower
        if (a.mmr === b.mmr) {
          if (a.username && b.username) {
            return a.username.localeCompare(b.username);
          }
        }
        if (a.mmr >= b.mmr) return -1;
        if (a.mmr < b.mmr) return 1;
        return 0;
      });
    }, [team?.members]);

    if (pinned) {
      return (
        <PinnedTeamTable
          team={pinned}
          compact={compact}
          useStrips={useStrips}
          organizationId={organizationId}
        />
      );
    }

    // Early return if team is undefined or has no members
    if (!team || members.length === 0) {
      return (
        <div className="p-4 text-center text-muted-foreground">
          <p>No team members found</p>
        </div>
      );
    }

    // UserStrip layout - compact horizontal cards with responsive grid
    if (useStrips) {
      return (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-1.5">
          {members.map((user: UserType) => (
            <UserStrip
              key={`TeamStrip-${user.pk}`}
              user={user}
              organizationId={organizationId}
              data-testid={`team-member-${user.pk}`}
            />
          ))}
        </div>
      );
    }

    // Default table layout
    return (
      <Table>
        <TableCaption>Team Members</TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead>Member</TableHead>
            <TableHead>MMR</TableHead>
            <TableHead className="hidden md:table-cell">Positions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {members.map((user: UserType, idx: number) => (
            <TableRow key={`TeamTableRow-${user.pk}`}>
              <TableCell>
                <PlayerPopover player={user}>
                  <div className="flex items-center gap-2 group/name hover:text-primary transition-colors">
                    <UserAvatar
                      user={user}
                      size="md"
                      className="hover:ring-2 hover:ring-primary transition-all"
                    />
                    <span
                      className={cn(
                        'group-hover/name:[text-decoration-line:var(--link-cue)]',
                        compact ? 'hidden' : 'hidden 2xl:inline',
                      )}
                    >
                      {DisplayName(user)}
                    </span>
                    <span
                      className={cn(
                        'group-hover/name:[text-decoration-line:var(--link-cue)]',
                        compact ? 'inline' : 'inline 2xl:hidden',
                      )}
                      title={DisplayName(user)}
                    >
                      {DisplayName(user, compact ? 6 : 12)}
                    </span>
                  </div>
                </PlayerPopover>
              </TableCell>
              <TableCell>{user.mmr ?? 'N/A'}</TableCell>
              <TableCell className="hidden md:table-cell">
                <RolePositions
                  user={user}
                  compact={compact}
                  disableTooltips={compact}
                />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    );
  },
  teamTablePropsAreEqual,
);

function PinnedName({ person }: { person: PinnedPerson }) {
  const full = personLabel(person);
  const body = (
    <div className="flex min-w-0 items-center gap-2">
      <UserAvatar
        user={person.available ? person.user : undefined}
        fallbackName={full}
        size="md"
      />
      <span className="min-w-0 break-words">{full}</span>
    </div>
  );
  return person.available ? (
    <PlayerPopover player={person.user as UserType}>{body}</PlayerPopover>
  ) : (
    body
  );
}

function PinnedTeamTable({
  team,
  compact,
  useStrips,
  organizationId,
}: {
  team: PinnedDisplayTeam;
  compact: boolean;
  useStrips: boolean;
  organizationId?: number;
}) {
  if (team.roster.length === 0) {
    return (
      <div className="p-4 text-center text-muted-foreground">
        <p>No team members recorded</p>
      </div>
    );
  }
  if (useStrips) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-1.5">
        {team.roster.map((person) =>
          person.available ? (
            <UserStrip
              key={`PinnedStrip-${person.pk}`}
              user={person.user as UserType}
              organizationId={organizationId}
              pinnedRating={person.rating}
              showPositions={false}
              data-testid={`team-member-${person.pk}`}
            />
          ) : (
            <div
              key={`PinnedStrip-${person.pk}`}
              className="flex items-center gap-2 rounded-lg border border-border/50 bg-muted/25 p-2"
              data-testid={`team-member-${person.pk}`}
            >
              <UserAvatar fallbackName={personLabel(person)} size="lg" />
              <span className="text-sm font-medium text-muted-foreground">
                {personLabel(person)}
              </span>
              <span className="flex-1" />
              <span
                className="font-mono text-xs"
                data-testid="user-strip-org-mmr"
              >
                {formatRating(person.rating)}
              </span>
            </div>
          ),
        )}
      </div>
    );
  }
  return (
    <Table className="table-fixed">
      <TableCaption>Recorded team members</TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead>Member</TableHead>
          <TableHead className={cn('text-right', compact ? 'w-20' : 'w-28')}>
            {compact ? 'MMR' : 'Recorded MMR'}
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {team.roster.map((person) => (
          <TableRow
            key={`PinnedTableRow-${person.pk}`}
            data-testid={`pinned-table-row-${person.pk}`}
          >
            <TableCell className="whitespace-normal">
              <PinnedName person={person} />
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {formatRating(person.rating)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
