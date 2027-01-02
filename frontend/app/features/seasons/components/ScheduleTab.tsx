import { useMemo } from 'react';
import { Spinner } from '~/components/ui/spinner';
import { useSeasonMatches } from '../queries';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { GenerateRoundButton } from './GenerateRoundButton';
import { hasMatchActions } from './matchActionRules';
import { MatchActions } from './MatchActions';
import { MatchCard } from './MatchCard';
import { ReportedQueue } from './ReportedQueue';

interface Props {
  season: SeasonDetail;
}

const REGULAR = { stage: 'regular' } as const;
const PLAYOFF = { stage: 'playoff' } as const;

export function groupByRound(
  matches: SeasonMatchOut[],
): [number, SeasonMatchOut[]][] {
  const rounds = new Map<number, SeasonMatchOut[]>();
  for (const m of matches) {
    const list = rounds.get(m.round) ?? [];
    list.push(m);
    rounds.set(m.round, list);
  }
  return [...rounds.entries()]
    .sort(([a], [b]) => a - b)
    .map(([round, list]) => [
      round,
      list.sort(
        (a, b) => a.division_id - b.division_id || a.position - b.position,
      ),
    ]);
}

export function ScheduleTab({ season }: Props) {
  const { data, isLoading, isError } = useSeasonMatches(season.pk, REGULAR);
  const { data: playoffs } = useSeasonMatches(
    season.viewer.can_staff ? season.pk : undefined,
    PLAYOFF,
  );
  const queued = useMemo(
    () => [...(data ?? []), ...(playoffs ?? [])],
    [data, playoffs],
  );
  const rounds = useMemo(() => groupByRound(data ?? []), [data]);
  const divisionNames = useMemo(
    () => new Map(season.divisions.map((d) => [d.pk, d.name])),
    [season.divisions],
  );
  const multiDivision = season.divisions.length > 1;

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
        Could not load the schedule.
      </p>
    );
  }
  if (rounds.length === 0) {
    return (
      <p
        className="py-8 text-center text-muted-foreground"
        data-testid="season-schedule-empty"
      >
        The schedule is generated when the regular season starts.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-6" data-testid="season-schedule">
      <ReportedQueue season={season} matches={queued} />
      <GenerateRoundButton season={season} />
      {rounds.map(([round, matches]) => (
        <section
          key={round}
          className="flex flex-col gap-2"
          data-testid={`season-schedule-round-${round}`}
        >
          <h3 className="font-semibold">Week {round}</h3>
          <div className="grid gap-2 md:grid-cols-2">
            {matches.map((m) => (
              <MatchCard
                key={m.pk}
                match={m}
                timezone={season.timezone}
                roundLabel={
                  multiDivision
                    ? `Week ${round} · ${divisionNames.get(m.division_id) ?? ''}`
                    : undefined
                }
                actions={
                  hasMatchActions(m, season) ? (
                    <MatchActions season={season} match={m} />
                  ) : undefined
                }
              />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
