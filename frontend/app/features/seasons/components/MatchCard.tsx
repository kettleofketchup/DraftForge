import type { ReactNode } from 'react';
import { Badge } from '~/components/ui/badge';
import { Card } from '~/components/ui/card';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { cn } from '~/lib/utils';
import { formatDateTime, MATCH_STATUS_LABELS } from '../format';
import type { SeasonMatchOut, TeamSlimOut } from '../schemas';

interface Props {
  match: SeasonMatchOut;
  /** The season (league) timezone, shown in the time tooltip. */
  timezone: string;
  /** "Week" for regular matches; playoff cards pass their round name. */
  roundLabel?: string;
  actions?: ReactNode;
  className?: string;
}

const isBye = (m: SeasonMatchOut) =>
  m.stage === 'regular' && m.team_a !== null && m.team_b === null;

const hasScore = (m: SeasonMatchOut) =>
  m.status === 'completed' || m.status === 'forfeit';

function TeamName({
  team,
  winnerId,
  testId,
}: {
  team: TeamSlimOut | null;
  winnerId: number | null;
  testId: string;
}) {
  const won = team !== null && team.pk === winnerId;
  return (
    <span
      className={cn(
        'min-w-0 wrap-anywhere',
        won ? 'font-semibold' : '',
        team?.status === 'withdrawn'
          ? 'text-muted-foreground line-through'
          : '',
      )}
      data-testid={testId}
    >
      {team?.name ?? 'TBD'}
    </span>
  );
}

function MatchTime({
  match,
  timezone,
}: {
  match: SeasonMatchOut;
  timezone: string;
}) {
  if (!match.scheduled_at) {
    return <span className="text-muted-foreground">Time not set</span>;
  }
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <time
            dateTime={match.scheduled_at}
            tabIndex={0}
            className="underline decoration-dotted underline-offset-2"
            data-testid={`season-match-time-${match.pk}`}
          >
            {formatDateTime(match.scheduled_at)}
          </time>
        </TooltipTrigger>
        <TooltipContent>
          {formatDateTime(match.scheduled_at, timezone)} ({timezone})
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

export function MatchCard({
  match,
  timezone,
  roundLabel,
  actions,
  className,
}: Props) {
  const label = roundLabel ?? `Week ${match.round}`;
  const bye = isBye(match);
  return (
    <Card
      className={cn('flex flex-col gap-2 p-3', className)}
      data-testid={`season-match-${match.pk}`}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span>{label}</span>
        {!bye && (
          <>
            <span aria-hidden>·</span>
            <MatchTime match={match} timezone={timezone} />
            <span aria-hidden>·</span>
            <span>Bo{match.best_of}</span>
          </>
        )}
        <Badge
          variant={match.status === 'cancelled' ? 'outline' : 'secondary'}
          className="ml-auto"
          data-testid={`season-match-status-${match.pk}`}
        >
          {bye ? 'Bye' : MATCH_STATUS_LABELS[match.status]}
        </Badge>
      </div>
      {bye ? (
        <div className="flex items-center gap-2">
          <TeamName
            team={match.team_a}
            winnerId={null}
            testId={`season-match-team-a-${match.pk}`}
          />
          <span className="text-sm text-muted-foreground">has a bye</span>
        </div>
      ) : (
        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
          <TeamName
            team={match.team_a}
            winnerId={match.winner_id}
            testId={`season-match-team-a-${match.pk}`}
          />
          <span
            className="text-center tabular-nums"
            data-testid={`season-match-score-${match.pk}`}
          >
            {match.double_forfeit
              ? 'Double forfeit'
              : hasScore(match)
                ? `${match.team_a_wins}–${match.team_b_wins}`
                : 'vs'}
          </span>
          <span className="text-right">
            <TeamName
              team={match.team_b}
              winnerId={match.winner_id}
              testId={`season-match-team-b-${match.pk}`}
            />
          </span>
        </div>
      )}
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </Card>
  );
}
