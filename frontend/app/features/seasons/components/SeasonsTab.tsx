import { Spinner } from '~/components/ui/spinner';
import { useLeagueSeasons } from '../queries';
import { NewSeasonButton } from './NewSeasonButton';
import { SeasonListRow } from './SeasonListRow';

interface Props {
  leagueId: number;
  /** New seasons default to the league's timezone. */
  leagueTimezone?: string;
}

export function SeasonsTab({ leagueId, leagueTimezone = 'UTC' }: Props) {
  const { data, isLoading, isError } = useLeagueSeasons(leagueId);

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
        Could not load seasons.
      </p>
    );
  }

  return (
    <section className="flex flex-col gap-3" data-testid="seasons-tab">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Seasons</h2>
        {data.viewer.can_manage && (
          <NewSeasonButton
            leagueId={leagueId}
            leagueTimezone={leagueTimezone}
          />
        )}
      </div>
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
