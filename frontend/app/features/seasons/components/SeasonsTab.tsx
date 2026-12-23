import { Loader2 } from 'lucide-react';
import { useLeagueSeasons } from '../queries';
import { SeasonListRow } from './SeasonListRow';

interface Props {
  leagueId: number;
}

export function SeasonsTab({ leagueId }: Props) {
  const { data, isLoading, isError } = useLeagueSeasons(leagueId);

  if (isLoading) {
    return (
      <div className="flex justify-center py-8">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (isError || !data) {
    return (
      <p className="py-8 text-center text-destructive">
        Could not load seasons.
      </p>
    );
  }

  return (
    <section className="flex flex-col gap-3" data-testid="seasons-tab">
      <h2 className="text-lg font-semibold">Seasons</h2>
      {data.results.length === 0 ? (
        <p
          className="py-8 text-center text-muted-foreground"
          data-testid="seasons-empty"
        >
          No seasons yet.
        </p>
      ) : (
        data.results.map((season) => (
          <SeasonListRow key={season.pk} leagueId={leagueId} season={season} />
        ))
      )}
    </section>
  );
}
