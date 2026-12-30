import { useMemo } from 'react';
import { Spinner } from '~/components/ui/spinner';
import { cn } from '~/lib/utils';
import { useSeasonMatches } from '../queries';
import type { SeasonDetail } from '../schemas';
import { hasMatchActions } from './matchActionRules';
import { MatchActions } from './MatchActions';
import { MatchCard } from './MatchCard';
import { groupByRound } from './ScheduleTab';

interface Props {
  season: SeasonDetail;
}

const PLAYOFF = { stage: 'playoff' } as const;

export function playoffRoundName(round: number, totalRounds: number): string {
  const fromEnd = totalRounds - round;
  if (fromEnd === 0) return 'Final';
  if (fromEnd === 1) return 'Semifinals';
  if (fromEnd === 2) return 'Quarterfinals';
  return `Round ${round}`;
}

const GRID_COLS: Record<number, string> = {
  1: 'md:grid-cols-1',
  2: 'md:grid-cols-2',
  3: 'md:grid-cols-3',
};

export function PlayoffBracket({ season }: Props) {
  const { data, isLoading, isError } = useSeasonMatches(season.pk, PLAYOFF);
  const rounds = useMemo(() => groupByRound(data ?? []), [data]);

  if (isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    );
  }
  if (isError) {
    return (
      <p className="py-8 text-center text-error" role="alert">
        Could not load the playoffs.
      </p>
    );
  }
  if (rounds.length === 0) {
    return (
      <p
        className="py-8 text-center text-muted-foreground"
        data-testid="season-playoffs-empty"
      >
        {season.playoff_size === 0
          ? 'This season has no playoffs.'
          : `The top ${season.playoff_size} teams enter the playoffs after the regular season.`}
      </p>
    );
  }
  const total = rounds.length;
  return (
    <div
      className={cn('grid gap-4', GRID_COLS[total] ?? 'md:grid-cols-3')}
      data-testid="season-playoffs"
    >
      {rounds.map(([round, matches]) => (
        <section
          key={round}
          className="flex flex-col justify-around gap-3"
          data-testid={`season-playoffs-round-${round}`}
        >
          <h3 className="font-semibold">{playoffRoundName(round, total)}</h3>
          {matches.map((m) => (
            <MatchCard
              key={m.pk}
              match={m}
              timezone={season.timezone}
              roundLabel={playoffRoundName(round, total)}
              actions={
                hasMatchActions(m, season) ? (
                  <MatchActions season={season} match={m} />
                ) : undefined
              }
            />
          ))}
        </section>
      ))}
    </div>
  );
}
