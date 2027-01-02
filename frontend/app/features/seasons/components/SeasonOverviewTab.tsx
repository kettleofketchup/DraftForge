import { useState } from 'react';
import { PrimaryButton } from '~/components/ui/buttons';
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
import { LeaveTeamButton } from './LeaveTeamButton';
import { MyNotificationsCard } from './MyNotificationsCard';
import { RegisterTeamDialog } from './RegisterTeamDialog';
import { RosterEditor } from './RosterEditor';
import { ViewerTeamCard } from './ViewerTeamCard';
import { WithdrawTeamButton } from './WithdrawTeamButton';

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
  const [registering, setRegistering] = useState(false);
  const tz = season.timezone;
  const playoffs =
    season.playoff_size === 0
      ? 'None'
      : `Top ${season.playoff_size}, single elimination, Bo${season.playoff_best_of}`;

  return (
    <div className="flex flex-col gap-4" data-testid="season-overview">
      {perms.canRegister && !teamId && (
        <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
          <span>Registration is open. Captains register a team here.</span>
          <PrimaryButton
            size="sm"
            type="button"
            onClick={() => setRegistering(true)}
            data-testid="season-register-team"
          >
            Register team
          </PrimaryButton>
        </Card>
      )}
      {registering && (
        <RegisterTeamDialog
          seasonId={season.pk}
          leagueId={season.league_id}
          onOpenChange={setRegistering}
        />
      )}
      {viewerTeam && (
        <ViewerTeamCard
          team={viewerTeam}
          isCaptain={perms.isCaptain}
          rosterLocked={perms.rosterLocked}
          roster={
            perms.isCaptain ? (
              <RosterEditor season={season} team={viewerTeam} />
            ) : undefined
          }
          actions={
            <>
              <WithdrawTeamButton season={season} team={viewerTeam} />
              <LeaveTeamButton season={season} team={viewerTeam} />
            </>
          }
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
            label="Team MMR total cap"
            value={season.team_mmr_total_cap?.toString() ?? 'No cap'}
          />
          <Fact
            label="Maximum player MMR"
            value={season.player_mmr_cap?.toString() ?? 'No cap'}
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
      <MyNotificationsCard seasonId={season.pk} />
    </div>
  );
}
