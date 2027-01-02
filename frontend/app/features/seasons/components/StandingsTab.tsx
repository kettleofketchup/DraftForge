import { Spinner } from '~/components/ui/spinner';
import { useSeasonStandings } from '../queries';
import type { SeasonDetail } from '../schemas';
import { StandingsTable } from './StandingsTable';

interface Props {
  season: SeasonDetail;
}

export function StandingsTab({ season }: Props) {
  const { data, isLoading, isError } = useSeasonStandings(season.pk);
  const names = new Map(season.divisions.map((d) => [d.pk, d.name]));

  if (isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    );
  }
  if (isError || !data) {
    return (
      <p className="py-8 text-center text-error" role="alert">
        Could not load the standings.
      </p>
    );
  }
  const showHeadings = data.divisions.length > 1;
  return (
    <div className="flex flex-col gap-6" data-testid="season-standings">
      {data.divisions.map((division) => (
        <section
          key={division.division_id}
          className="flex flex-col gap-2"
          data-testid={`season-standings-division-${division.division_id}`}
        >
          {showHeadings && (
            <h3 className="font-semibold">
              {names.get(division.division_id) ?? 'Division'}
            </h3>
          )}
          <StandingsTable
            rows={division.rows}
            season={season}
            testIdPrefix={`season-standings-${division.division_id}`}
          />
        </section>
      ))}
    </div>
  );
}
