import { format } from 'date-fns';
import { History, Trophy, Users } from 'lucide-react';
import { useMemo } from 'react';
import { RosterStatusBadge } from '~/components/team/manage/RosterStatusBadge';
import type { TeamType } from '~/components/tournament/types';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { InfoDialog } from '~/components/ui/dialogs';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '~/components/ui/table';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useTeamState } from '~/features/team-states/queries';
import type { PinnedTeamReference } from '~/features/team-states/schemas';
import {
  formatRating,
  personLabel,
  pinnedTeamName,
  toDisplayTeam,
  type PinnedDisplayTeam,
  type PinnedPerson,
} from '~/features/team-states/view';
import { useUserStore } from '~/store/userStore';

export function recordedAtLabel(recordedAt: string): string {
  return `Recorded ${format(new Date(recordedAt), 'PPp')}`;
}

export function RecordedStateLabel({ team }: { team: PinnedDisplayTeam }) {
  return (
    <div
      className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground"
      data-testid="pinned-state-label"
    >
      <Badge variant="outline">
        <History aria-hidden />
        Historical · Revision {team.revision}
      </Badge>
      <time dateTime={team.recordedAt}>{recordedAtLabel(team.recordedAt)}</time>
    </div>
  );
}

function PersonCell({ person }: { person: PinnedPerson }) {
  const label = personLabel(person);
  return (
    <span className="flex items-center gap-3">
      <UserAvatar
        user={person.available ? person.user : undefined}
        fallbackName={label}
        size="md"
      />
      <span
        className={
          person.available ? 'font-medium' : 'font-medium text-muted-foreground'
        }
      >
        {label}
      </span>
    </span>
  );
}

function PinnedRosterSection({
  title,
  people,
  status,
}: {
  title: string;
  people: PinnedPerson[];
  status: 'standin' | 'dropout';
}) {
  if (people.length === 0) return null;
  return (
    <div className="mt-4">
      <h5 className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2">
        {title}
      </h5>
      <ul className="flex flex-col gap-2">
        {people.map((p) => (
          <li
            key={`pinned-${status}-${p.pk}`}
            data-testid={`pinned-${status}-${p.pk}`}
            className="flex items-center gap-3 px-3"
          >
            <PersonCell person={p} />
            <RosterStatusBadge status={status} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export interface TeamPinnedDetailProps {
  reference: PinnedTeamReference;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Explicit navigation to today's team; omitted where the live team is already shown. */
  onViewCurrent?: (team: TeamType) => void;
}

/** Read-only detail of one recorded team state. Never loads or manages the live team. */
export function TeamPinnedDetail({
  reference,
  open,
  onOpenChange,
  onViewCurrent,
}: TeamPinnedDetailProps) {
  const team = useMemo(() => toDisplayTeam(reference.state), [reference.state]);
  const teamName = pinnedTeamName(team);
  const currentTeam = useUserStore((s) =>
    s.tournament?.teams?.find((t) => t.pk === team.teamIdentityId),
  );

  return (
    <InfoDialog
      open={open}
      onOpenChange={onOpenChange}
      title={teamName}
      description={`${teamName}, historical revision ${team.revision}. Names and avatars are current.`}
      size="lg"
      data-testid="team-pinned-detail"
    >
      <div className="flex flex-col gap-2 mb-4">
        <RecordedStateLabel team={team} />
        <p className="text-xs text-muted-foreground">
          Roster, leadership and ratings as recorded. Names and avatars are
          current.
        </p>
        {onViewCurrent && (
          <div>
            <SecondaryButton
              size="sm"
              className="min-h-11 sm:min-h-8"
              disabled={!currentTeam}
              onClick={() => currentTeam && onViewCurrent(currentTeam)}
              data-testid="pinned-view-current"
            >
              {currentTeam ? 'View current team' : 'Current team unavailable'}
            </SecondaryButton>
          </div>
        )}
      </div>

      <div
        className="flex flex-wrap items-center gap-4 text-sm text-muted-foreground mb-4"
        data-testid="pinned-total"
      >
        <span className="flex items-center gap-1.5">
          <Users className="h-4 w-4" aria-hidden />
          {team.roster.length} players
        </span>
        <span className="flex items-center gap-1.5">
          <Trophy className="h-4 w-4 text-medal-gold" aria-hidden />
          {formatRating(team.averageDraftMmr)} avg recorded MMR
        </span>
        <span className="text-muted-foreground/70">
          ({formatRating(team.totalDraftMmr)} total)
        </span>
      </div>

      {team.captain && (
        <div
          className="flex items-center gap-3 p-3 bg-muted/50 rounded-lg"
          data-testid="pinned-captain"
        >
          <PersonCell person={team.captain} />
          <RosterStatusBadge status="captain" />
        </div>
      )}
      {team.deputy && (
        <div
          className="flex items-center gap-3 px-3 py-2 mt-2"
          data-testid="pinned-deputy"
        >
          <PersonCell person={team.deputy} />
          <RosterStatusBadge status="deputy" />
        </div>
      )}

      {team.roster.length > 0 ? (
        <div className="mt-4">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[50px]">#</TableHead>
                <TableHead>Player</TableHead>
                <TableHead className="text-right">Recorded MMR</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {team.roster.map((person, idx) => (
                <TableRow
                  key={`pinned-row-${person.pk}`}
                  data-testid={`pinned-row-${person.pk}`}
                >
                  <TableCell className="font-medium text-muted-foreground">
                    {idx + 1}
                  </TableCell>
                  <TableCell>
                    <span className="flex items-center gap-2">
                      <PersonCell person={person} />
                      {person.isCaptain && (
                        <span className="text-xs text-primary">(C)</span>
                      )}
                    </span>
                  </TableCell>
                  <TableCell className="text-right">
                    {formatRating(person.rating)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : (
        <div className="p-8 text-center text-muted-foreground">
          No players recorded
        </div>
      )}

      <PinnedRosterSection
        title="Stand-ins"
        people={team.dropins}
        status="standin"
      />
      <PinnedRosterSection
        title="Dropouts"
        people={team.lefts}
        status="dropout"
      />
    </InfoDialog>
  );
}

export interface TeamStateDialogProps {
  stateId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Loads a recorded state by id (e.g. from a team history row) and shows it read-only. */
export function TeamStateDialog({
  stateId,
  open,
  onOpenChange,
}: TeamStateDialogProps) {
  const query = useTeamState(open ? stateId : null);
  const state = query.data;
  if (state) {
    return (
      <TeamPinnedDetail
        reference={{ mode: 'pinned', stateId: state.id, state }}
        open={open}
        onOpenChange={onOpenChange}
      />
    );
  }
  return (
    <InfoDialog
      open={open}
      onOpenChange={onOpenChange}
      title="Recorded team state"
      size="md"
      data-testid="team-state-dialog"
    >
      <p className="text-sm text-muted-foreground">
        {query.isPending
          ? 'Loading recorded state…'
          : query.isError
            ? 'The recorded state could not be loaded. Try again.'
            : 'Recorded state unavailable.'}
      </p>
    </InfoDialog>
  );
}
