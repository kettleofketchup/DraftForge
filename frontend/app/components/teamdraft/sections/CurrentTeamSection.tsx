import { memo, useMemo } from 'react';
import { TeamTable } from '~/components/team/teamTable/teamTable';
import { DisplayName } from '~/components/user/avatar';
import { useDraftDisplayContext } from '~/features/draft-history/context';
import {
  HistoricalFallback,
  PinnedCurrentTeam,
} from '~/features/draft-history/PinnedDraftViews';
import { useUserStore } from '~/store/userStore';
import { TeamPositionCoverageRow } from '../TeamPositionCoverage';

// Granular selectors
const selectTeams = (state: ReturnType<typeof useUserStore.getState>) =>
  state.tournament?.teams;
const selectCurDraftRoundCaptainPk = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.curDraftRound?.captain?.pk;
const selectCurDraftRoundCaptain = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.curDraftRound?.captain;
const selectOrganizationPk = (
  state: ReturnType<typeof useUserStore.getState>,
) => state.tournament?.organization_pk;

export const CurrentTeamSection = memo(() => {
  const context = useDraftDisplayContext();
  if (context.mode === 'pinned') return <PinnedCurrentTeam context={context} />;
  if (context.mode !== 'live')
    return (
      <div className="flex-1">
        <HistoricalFallback context={context} />
      </div>
    );
  return <LiveCurrentTeamSection />;
});

CurrentTeamSection.displayName = 'CurrentTeamSection';

const LiveCurrentTeamSection = memo(() => {
  const teams = useUserStore(selectTeams);
  const curDraftRoundCaptainPk = useUserStore(selectCurDraftRoundCaptainPk);
  const curDraftRoundCaptain = useUserStore(selectCurDraftRoundCaptain);
  const organizationPk = useUserStore(selectOrganizationPk);

  // Get current team
  const currentTeam = useMemo(() => {
    return teams?.find((t) => t.captain?.pk === curDraftRoundCaptainPk);
  }, [teams, curDraftRoundCaptainPk]);

  const teamName = curDraftRoundCaptain
    ? `${DisplayName(curDraftRoundCaptain)}'s Team`
    : 'Current Team';

  return (
    <div className="flex-1 flex flex-col gap-2 overflow-visible">
      {/* Team Position Coverage - centered across the section */}
      <TeamPositionCoverageRow
        team={currentTeam}
        className="mb-2 pt-2"
        teamName={teamName}
      />

      {/* Team Members */}
      <div>
        <h3 className="text-xs md:text-sm font-medium text-muted-foreground mb-1 text-center lg:text-left">
          {teamName}
        </h3>
        <TeamTable
          team={currentTeam}
          compact
          useStrips
          organizationId={organizationPk ?? undefined}
        />
      </div>
    </div>
  );
});

LiveCurrentTeamSection.displayName = 'LiveCurrentTeamSection';
