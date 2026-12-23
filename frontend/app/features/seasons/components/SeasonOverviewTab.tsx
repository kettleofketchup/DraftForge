import { Card } from '~/components/ui/card';
import {
  formatDateTime,
  formatDescription,
  POINTS_MODEL_LABELS,
  tiebreakerLabel,
  weeklySlotLabel,
} from '../format';
import { seasonPermissions } from '../permissions';
import { useSeasonTeams } from '../queries';
import type { SeasonDetail } from '../schemas';
import { ViewerTeamCard } from './ViewerTeamCard';

interface Props {
  season: SeasonDetail;
}

function Fact({
  label,
  value,
  testId,
}: {
  label: string;
  value: string;
  testId?: string;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs uppercase tracking-wide text-muted-foreground">
        {label}
      </dt>
      <dd className="wrap-anywhere" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}

export function SeasonOverviewTab({ season }: Props) {
  const perms = seasonPermissions(season);
  const teamId = season.viewer.team_id;
  const { data: teams } = useSeasonTeams(teamId ? season.pk : undefined);
  const viewerTeam = teams?.find((t) => t.pk === teamId) ?? null;
  const tz = season.timezone;
  const playoffs =
    season.playoff_size === 0
      ? 'None'
      : `Top ${season.playoff_size}, single elimination, Bo${season.playoff_best_of}`;

  return (
    <div className="flex flex-col gap-4" data-testid="season-overview">
      {viewerTeam && (
        <ViewerTeamCard
          team={viewerTeam}
          isCaptain={perms.isCaptain}
          rosterLocked={perms.rosterLocked}
        />
      )}
      {season.description && (
        <p className="whitespace-pre-line wrap-anywhere">
          {season.description}
        </p>
      )}
      <Card className="p-4">
        <h3 className="mb-3 font-semibold">Key dates</h3>
        <dl className="grid gap-3 sm:grid-cols-2">
          <Fact
            label="Registration opens"
            value={formatDateTime(season.registration_opens_at, tz)}
          />
          <Fact
            label="Registration closes"
            value={formatDateTime(season.registration_closes_at, tz)}
          />
          <Fact
            label="Roster lock"
            value={formatDateTime(season.roster_lock_at, tz)}
          />
          <Fact
            label="Season starts"
            value={formatDateTime(season.season_starts_at, tz)}
          />
        </dl>
      </Card>
      <Card className="p-4">
        <h3 className="mb-3 font-semibold">Rules</h3>
        <dl className="grid gap-3 sm:grid-cols-2">
          <Fact
            label="Roster"
            value={`${season.roster_min}-${season.roster_max} players`}
          />
          <Fact
            label="MMR cap"
            value={season.mmr_cap ? `Team average ${season.mmr_cap}` : 'No cap'}
          />
          <Fact
            label="Format"
            value={formatDescription(season)}
            testId="season-rules-format"
          />
          <Fact label="Weekly match slot" value={weeklySlotLabel(season)} />
          <Fact
            label="Points"
            value={POINTS_MODEL_LABELS[season.points_model]}
          />
          <Fact
            label="Rescheduling window"
            value={`±${season.reschedule_window_days} days from the weekly slot`}
          />
          <Fact
            label="Tiebreakers"
            value={season.tiebreakers
              .map((t) => tiebreakerLabel(t, season.format))
              .join(' › ')}
          />
          <Fact label="Playoffs" value={playoffs} />
        </dl>
      </Card>
    </div>
  );
}
