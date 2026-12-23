import type { SeasonDetail, SeasonTeamOut } from '../schemas';
import { SeasonTeamsTable } from './SeasonTeamsTable';
import { useTeamDecisionActions } from './TeamDecisionActions';

interface Props {
  season: SeasonDetail;
  teams: SeasonTeamOut[];
}

/** Pending teams awaiting an admin decision; renders nothing when none are pending. */
export function ApprovalsSection({ season, teams }: Props) {
  const pendingTeams = teams.filter((t) => t.status === 'pending');
  const { actions, dialogs, pending } = useTeamDecisionActions(season);
  if (pendingTeams.length === 0) return null;
  return (
    <section className="flex flex-col gap-3" data-testid="season-approvals">
      <h3 className="text-base font-semibold">Approvals</h3>
      <SeasonTeamsTable
        teams={pendingTeams}
        testIdPrefix="season-approval"
        columns={['team', 'captain', 'approval']}
        actions={actions}
        pending={pending}
      />
      {dialogs}
    </section>
  );
}
